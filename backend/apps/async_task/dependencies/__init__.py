# -*- coding: utf-8 -*-
# @文件说明: 依赖注入模块

from backend.apps.async_task.dependencies.redis import (
    get_redis_pool,
    get_redis_connection,
    get_redis,
)

__all__ = [
    "get_redis_pool",
    "get_redis_connection",
    "get_redis",
]
