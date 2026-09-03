# -*- coding: utf-8 -*-
from backend.core.cache.redis_pool import (
    init_redis_pool,
    close_redis_pool,
    get_redis,
    get_redis_or_none,
)
from backend.core.cache.cache import (
    cached_api,
    invalidate_keys,
    invalidate_for,
    make_cache_key,
    TTL_SHORT,
    TTL_MEDIUM,
    TTL_LONG,
)

__all__ = [
    "init_redis_pool",
    "close_redis_pool",
    "get_redis",
    "get_redis_or_none",
    "cached_api",
    "invalidate_keys",
    "invalidate_for",
    "make_cache_key",
    "TTL_SHORT",
    "TTL_MEDIUM",
    "TTL_LONG",
]
