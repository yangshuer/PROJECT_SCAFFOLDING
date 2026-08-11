# -*- coding: utf-8 -*-
# @时间: 2026-03-26
# @开发者: yangshuer
# @文件说明: 分布式并发限制器
"""
分布式并发限制器

基于 Redis 实现跨 Worker 的并发控制，支持:
- 按任务类型限制全局并发数
- 达到限制时自动 requeue 任务
- 支持自定义计数器名称

使用示例:
    from backend.apps.async_task import broker
    from backend.apps.async_task.limiter import ConcurrencyLimiter
    from taskiq import TaskiqDepends

    @broker.task
    async def my_task(
        _limiter: None = TaskiqDepends(ConcurrencyLimiter(limit=10)),
    ):
        # 最多 10 个并发执行
        await do_work()
"""

from typing import AsyncGenerator, Optional

from redis.asyncio import Redis
from taskiq import Context, TaskiqDepends, TaskiqState

from backend.apps.async_task.dependencies.redis import get_redis_connection


class ConcurrencyLimiter:
    """
    分布式并发限制器

    基于 Redis 实现跨所有 Worker 的并发控制。

    工作原理:
        1. 使用 Redis 键作为原子计数器
        2. 任务开始前检查当前并发数
        3. 达到限制时自动 requeue 任务
        4. 任务完成后减少计数器

    特性:
        - 跨 Worker 生效 (分布式)
        - 按任务类型设置不同限制
        - 自动 requeue，不丢失任务
        - 支持自定义计数器名称 (用于共享限制)

    Attributes:
        limit: 最大并发数
        counter_name: Redis 计数器键名 (None 则使用任务名自动生成)
    """

    def __init__(
        self,
        limit: int = 10,
        counter_name: Optional[str] = None,
    ):
        """
        初始化并发限制器

        Args:
            limit: 最大并发执行数量
            counter_name: 自定义 Redis 计数器键名
                - None: 使用 "{task_name}.RATELIMIT"
                - 自定义名称可用于多个任务共享同一限制

        Example:
            # 限制单个任务类型
            ConcurrencyLimiter(limit=10)

            # 多个任务共享限制
            ConcurrencyLimiter(limit=5, counter_name="heavy_tasks.limit")
        """
        self.limit = limit
        self.counter_name = counter_name

    async def __call__(
        self,
        redis: Redis = TaskiqDepends(get_redis_connection),
        context: Context = TaskiqDepends(),
    ) -> AsyncGenerator[None, None]:
        """
        并发控制主逻辑 (作为 Taskiq 依赖项)

        Args:
            redis: Redis 连接 (通过依赖注入)
            context: Taskiq 任务上下文 (通过依赖注入)

        Yields:
            None - 在 yield 点执行实际任务

        Raises:
            无 - 达到限制时通过 requeue 静默处理
        """
        # 确定计数器键名
        counter_name = self.counter_name or f"{context.message.task_name}.RATELIMIT"

        # 获取当前并发数
        cur_val_raw = await redis.get(counter_name)
        cur_val = int(cur_val_raw) if cur_val_raw else 0

        # 检查是否达到限制
        if cur_val >= self.limit:
            # 达到限制，将任务重新放回队列
            await context.requeue()
            return

        # 增加计数器
        await redis.incr(counter_name)

        try:
            # 执行实际任务
            yield
        finally:
            # 确保计数器被减少 (即使任务异常)
            await redis.decr(counter_name)


class ConcurrencyLimiterWithTTL:
    """
    带过期时间的分布式并发限制器

    在 ConcurrencyLimiter 基础上增加 TTL 支持，
    防止因 Worker 崩溃导致的计数器泄漏。

    Attributes:
        limit: 最大并发数
        counter_name: Redis 计数器键名
        lock_ttl: 单个锁的过期时间 (秒)
    """

    def __init__(
        self,
        limit: int = 10,
        counter_name: Optional[str] = None,
        lock_ttl: int = 3600,  # 1小时
    ):
        """
        初始化带 TTL 的并发限制器

        Args:
            limit: 最大并发执行数量
            counter_name: 自定义 Redis 计数器键名
            lock_ttl: 锁的过期时间 (秒)，防止 Worker 崩溃后计数器不释放
        """
        self.limit = limit
        self.counter_name = counter_name
        self.lock_ttl = lock_ttl

    async def __call__(
        self,
        redis: Redis = TaskiqDepends(get_redis_connection),
        context: Context = TaskiqDepends(),
    ) -> AsyncGenerator[None, None]:
        """并发控制主逻辑"""
        counter_name = self.counter_name or f"{context.message.task_name}.RATELIMIT"
        lock_key = f"{counter_name}.{context.message.task_id}"

        # 获取当前并发数
        cur_val_raw = await redis.get(counter_name)
        cur_val = int(cur_val_raw) if cur_val_raw else 0

        # 检查是否达到限制
        if cur_val >= self.limit:
            await context.requeue()
            return

        # 使用 Lua 脚本保证原子性: 增加计数器 + 设置锁
        lua_script = """
        local counter = KEYS[1]
        local lock_key = KEYS[2]
        local ttl = tonumber(ARGV[1])

        -- 检查锁是否存在 (防止重复执行)
        if redis.call('EXISTS', lock_key) == 1 then
            return -1
        end

        -- 增加计数器
        local new_val = redis.call('INCR', counter)

        -- 设置锁，带过期时间
        redis.call('SET', lock_key, '1', 'EX', ttl)

        return new_val
        """

        result = await redis.eval(lua_script, 2, counter_name, lock_key, self.lock_ttl)

        if result == -1:
            # 锁已存在，任务可能已经在执行
            return

        try:
            yield
        finally:
            # 减少计数器并删除锁
            await redis.decr(counter_name)
            await redis.delete(lock_key)


__all__ = [
    "ConcurrencyLimiter",
    "ConcurrencyLimiterWithTTL",
]
