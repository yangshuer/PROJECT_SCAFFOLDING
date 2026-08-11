# -*- coding: utf-8 -*-
# @时间: 2026-03-26
# @开发者: yangshuer
# @文件说明: Redis 依赖注入
"""
Redis 依赖注入模块

提供 Taskiq 任务的 Redis 连接依赖注入支持。

使用示例:
    from taskiq import TaskiqDepends
    from redis.asyncio import Redis
    from backend.apps.async_task.dependencies.redis import get_redis_connection

    @broker.task
    async def my_task(redis: Redis = TaskiqDepends(get_redis_connection)):
        await redis.set("key", "value")
        return await redis.get("key")
"""

from typing import AsyncGenerator

from redis.asyncio import ConnectionPool, Redis
from taskiq import TaskiqDepends, TaskiqState


def get_redis_pool(state: TaskiqState = TaskiqDepends()) -> ConnectionPool:
    """
    获取 Redis 连接池

    从 Taskiq 的全局状态中获取预先创建的 Redis 连接池。
    连接池在 Worker 启动时创建，在 Worker 关闭时销毁。

    Args:
        state: Taskiq 全局状态对象

    Returns:
        Redis 连接池实例

    Raises:
        AttributeError: 如果 Worker 启动时未创建连接池
    """
    if not hasattr(state, "redis_pool"):
        raise AttributeError(
            "Redis pool not found in TaskiqState. "
            "Make sure the Worker startup event is configured."
        )
    return state.redis_pool


async def get_redis_connection(
    pool: ConnectionPool = TaskiqDepends(get_redis_pool),
) -> AsyncGenerator[Redis, None]:
    """
    获取 Redis 连接 (生成器模式)

    从连接池中获取一个 Redis 连接，并在使用完毕后自动释放。
    使用上下文管理器确保连接的正确关闭。

    这是推荐的使用方式，因为它能确保连接被正确释放。

    Args:
        pool: Redis 连接池 (通过依赖注入获取)

    Yields:
        Redis 连接实例

    Example:
        @broker.task
        async def my_task(
            redis: Redis = TaskiqDepends(get_redis_connection),
        ):
            await redis.set("key", "value")
    """
    async with Redis(connection_pool=pool) as conn:
        yield conn


async def get_redis(
    pool: ConnectionPool = TaskiqDepends(get_redis_pool),
) -> Redis:
    """
    获取 Redis 连接 (非生成器模式)

    直接返回 Redis 客户端实例，不使用上下文管理器。
    注意: 这种方式不会自动关闭连接，适用于短生命周期的操作。

    对于大多数场景，推荐使用 get_redis_connection。

    Args:
        pool: Redis 连接池 (通过依赖注入获取)

    Returns:
        Redis 客户端实例

    Example:
        @broker.task
        async def my_task(
            redis: Redis = TaskiqDepends(get_redis),
        ):
            # 短期操作
            return await redis.get("key")
    """
    return Redis(connection_pool=pool)


__all__ = [
    "get_redis_pool",
    "get_redis_connection",
    "get_redis",
]
