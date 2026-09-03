# -*- coding: utf-8 -*-
# @时间: 2026-03-26
# @开发者: yangshuer
# @文件说明: 分布式并发限制器
"""
分布式并发限制器

基于 Redis Lua 实现跨 Worker 的原子并发控制，支持:
- 按任务类型限制全局并发数（判定+计数+加锁单脚本原子完成，无竞态窗口）
- 达到限制时自动 requeue 任务
- 崩溃自愈：锁与计数器均带 TTL，worker 崩溃后计数泄漏在 TTL 到期后自动恢复
- 同 task_id 重入保护（重试轮次不会重复计数）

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
from taskiq import Context, TaskiqDepends

from backend.apps.async_task.dependencies.redis import get_redis_connection

# 原子获取：锁重入检查 + 满载判定 + 计数自增（带滚动 TTL，崩溃后整体自愈）+ 加锁，
# 一次脚本完成——历史上 get/incr 两步写在 Lua 外，并发 worker 同时读到
# cur < limit 会双双通过导致超限
_ACQUIRE_SCRIPT = """
local counter = KEYS[1]
local lock_key = KEYS[2]
local limit = tonumber(ARGV[1])
local ttl = tonumber(ARGV[2])

-- 同 task_id 重入（重试轮次）不重复计数
if redis.call('EXISTS', lock_key) == 1 then
    return -1
end

local cur = tonumber(redis.call('GET', counter) or '0')
if cur >= limit then
    return -2
end

redis.call('INCR', counter)
-- 计数器滚动 TTL：所有 worker 崩溃后键在 TTL 到期时整体消失，容量自愈
redis.call('EXPIRE', counter, ttl)
redis.call('SET', lock_key, '1', 'EX', ttl)
return cur + 1
"""

# 原子释放：计数减一（floor 0 防负）+ 删锁
_RELEASE_SCRIPT = """
local counter = KEYS[1]
local lock_key = KEYS[2]
redis.call('DECR', counter)
if tonumber(redis.call('GET', counter) or '0') < 0 then
    redis.call('SET', counter, '0')
end
redis.call('DEL', lock_key)
return 1
"""


class ConcurrencyLimiter:
    """
    分布式并发限制器（原子实现）

    工作原理:
        1. 获取：Lua 原子完成「重入检查 → 满载判定 → 计数自增 → 加锁」
        2. 满载时 requeue 任务，稍后重试
        3. 完成/异常时 Lua 原子「计数减一 → 删锁」
        4. worker 崩溃后：锁 TTL 到期失效；计数器滚动 TTL 到期后整体归零自愈

    Attributes:
        limit: 最大并发数
        counter_name: Redis 计数器键名 (None 则使用任务名自动生成)
        lock_ttl: 锁与计数器的 TTL (秒)。须大于任务最长执行时长；
            该值同时是崩溃后计数泄漏的自愈周期
    """

    def __init__(
        self,
        limit: int = 10,
        counter_name: Optional[str] = None,
        lock_ttl: int = 3600,  # 1 小时
    ):
        """
        Args:
            limit: 最大并发执行数量
            counter_name: 自定义 Redis 计数器键名
                - None: 使用 "{task_name}.RATELIMIT"
                - 自定义名称可用于多个任务共享同一限制
            lock_ttl: 锁/计数器过期秒数

        Example:
            ConcurrencyLimiter(limit=10)

            # 多个任务共享限制
            ConcurrencyLimiter(limit=5, counter_name="heavy_tasks.limit")
        """
        self.limit = limit
        self.counter_name = counter_name
        self.lock_ttl = lock_ttl

    async def __call__(
        self,
        redis: Redis = TaskiqDepends(get_redis_connection),
        context: Context = TaskiqDepends(),
    ) -> AsyncGenerator[None, None]:
        """并发控制主逻辑 (作为 Taskiq 依赖项)

        Yields:
            None - 在 yield 点执行实际任务

        Raises:
            无 - 满载/重入时通过 requeue 或静默返回处理
        """
        counter_name = self.counter_name or f"{context.message.task_name}.RATELIMIT"
        lock_key = f"{counter_name}.{context.message.task_id}"

        result = await redis.eval(
            _ACQUIRE_SCRIPT, 2, counter_name, lock_key, self.limit, self.lock_ttl
        )
        result = int(result)

        if result == -1:
            # 同 task_id 已在执行（重试轮次重入），不重复执行也不重复计数
            return
        if result == -2:
            # 满载：重新入队，稍后重试
            await context.requeue()
            return

        try:
            yield
        finally:
            # 异常路径也必须释放计数与锁
            await redis.eval(_RELEASE_SCRIPT, 2, counter_name, lock_key)


__all__ = ["ConcurrencyLimiter"]
