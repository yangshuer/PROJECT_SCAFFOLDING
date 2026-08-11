# -*- coding: utf-8 -*-
import logging
from typing import Optional

import redis.asyncio as aioredis
from redis.asyncio import ConnectionPool

from backend.config import Config

logger = logging.getLogger(__name__)

_pool: Optional[ConnectionPool] = None
_client: Optional[aioredis.Redis] = None


async def init_redis_pool(
    url: Optional[str] = None, max_connections: Optional[int] = None
) -> aioredis.Redis:
    """创建全局共享 Redis 连接池。在 server_runner before_server_start 中调用。

    max_connections 优先级: 显式传参 > Config.redis.max_connections > 100。
    （历史默认 20 在压测中被证实为并发瓶颈——对话锁/ExecutionTracker/RateLimiter
    等共享消费者会瞬间耗尽 20 条连接，抛 MaxConnectionsError 导致 chat 请求失败。）
    """
    global _pool, _client
    redis_url = url or getattr(Config.redis, "url", None)
    if not redis_url:
        redis_url = (
            f"redis://:{Config.redis.password}@{Config.redis.host}"
            f":{Config.redis.port}/{Config.redis.db}"
        )
    if max_connections is None:
        # 三级兜底: 显式传参 > Config.redis.max_connections > 100
        max_connections = getattr(Config.redis, "max_connections", 100)
    _pool = ConnectionPool.from_url(
        redis_url,
        max_connections=max_connections,
        decode_responses=True,
        socket_timeout=5,
        socket_connect_timeout=3,
        # 远程公网 Redis：开启 TCP keepalive 及时探测僵死连接，
        # 配合 health_check_interval=30 主动回收，避免池中持有死连接。
        socket_keepalive=True,
        retry_on_timeout=True,
        health_check_interval=30,
    )
    _client = aioredis.Redis(connection_pool=_pool)
    logger.info("Shared Redis pool created (max_connections=%d)", max_connections)
    return _client


async def close_redis_pool() -> None:
    """关闭全局 Redis 连接池。在 server_runner after_server_stop 中调用。"""
    global _pool, _client
    if _client:
        await _client.aclose()
    if _pool:
        await _pool.disconnect()
    _client = None
    _pool = None
    logger.info("Shared Redis pool closed")


def get_redis() -> aioredis.Redis:
    """获取共享 Redis 客户端。未初始化时抛 RuntimeError。"""
    if _client is None:
        raise RuntimeError(
            "Redis pool not initialized. Call init_redis_pool() first."
        )
    return _client


def get_redis_or_none() -> Optional[aioredis.Redis]:
    """获取共享 Redis 客户端，未初始化时返回 None（用于最佳努力缓存写入）。"""
    return _client


def get_pool_stats() -> dict:
    """返回共享 Redis 连接池使用统计（用于 /metrics 监控）。

    redis-py 异步 ConnectionPool 暴露:
      - max_connections: 池上限
      - _in_use_connections: 已借出连接数
      - _available_connections: 空闲连接数
    utilization = in_use / max_connections，>0.8 应预警。
    """
    if _pool is None:
        return {"initialized": False}
    try:
        in_use = len(_pool._in_use_connections)
        available = len(_pool._available_connections)
        max_conn = _pool.max_connections
        return {
            "initialized": True,
            "max_connections": max_conn,
            "in_use": in_use,
            "available": available,
            "utilization": round(in_use / max_conn, 4) if max_conn else 0,
        }
    except Exception as e:
        logger.warning("get_pool_stats failed: %r", e)
        return {"initialized": True, "error": str(e)}
