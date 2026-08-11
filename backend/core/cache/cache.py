# -*- coding: utf-8 -*-
# @文件说明: Redis API 响应缓存装饰器（通用，无业务失效函数）

import hashlib
import json
import logging
from functools import wraps
from typing import Callable, Optional

from backend.core.cache.redis_pool import get_redis_or_none

logger = logging.getLogger(__name__)

TTL_SHORT = 30
TTL_MEDIUM = 120
TTL_LONG = 600


def _make_cache_key(prefix: str, key_parts: dict) -> str:
    sorted_items = sorted(key_parts.items())
    args_str = ":".join(f"{k}={v}" for k, v in sorted_items if v is not None)
    if len(args_str) > 200:
        args_str = hashlib.md5(args_str.encode()).hexdigest()
    return f"api:{prefix}:{args_str}"


def cached_api(
    key_prefix: str,
    ttl: int = TTL_MEDIUM,
    key_builder: Optional[Callable] = None,
):
    """Sanic GET handler 缓存装饰器。

    缓存序列化后的 JSON 响应体，仅缓存 200 响应；
    添加 ``X-Cache: HIT/MISS/BYPASS`` 响应头便于调试。

    Args:
        key_prefix: 缓存键命名空间，如 ``todos:list``
        ttl: 过期时间（秒）
        key_builder: 可选的自定义缓存键构建函数 ``(request, **kwargs) -> dict``。
            注意：涉及用户私有数据的接口，``key_builder`` 必须把 ``user_id`` 纳入
            返回字典，否则会出现跨用户缓存串号（IDOR 风险）。
    """

    def decorator(func):
        @wraps(func)
        async def wrapper(*args, **kwargs):
            from sanic import Request

            request = args[0] if args and isinstance(args[0], Request) else None

            _skip_cache = request is not None and (
                request.args.get("no_cache") or request.args.get("_t")
            )

            if not _skip_cache:
                if key_builder and request is not None:
                    key_parts = key_builder(request, **kwargs)
                else:
                    key_parts = dict(request.args) if request else {}
                    key_parts.update({k: str(v) for k, v in kwargs.items()})

                cache_key = _make_cache_key(key_prefix, key_parts)

                r = get_redis_or_none()
                if r is not None:
                    try:
                        cached = await r.get(cache_key)
                        if cached is not None:
                            from sanic.response import json as sanic_json

                            resp = sanic_json(json.loads(cached))
                            resp.headers["X-Cache"] = "HIT"
                            return resp
                    except Exception:
                        pass

            response = await func(*args, **kwargs)

            if not _skip_cache:
                r = get_redis_or_none()
                if r is not None and hasattr(response, "status") and response.status == 200:
                    try:
                        body = response.body
                        if isinstance(body, bytes):
                            await r.setex(cache_key, ttl, body.decode("utf-8"))
                    except Exception:
                        pass

            if hasattr(response, "headers"):
                response.headers["X-Cache"] = "BYPASS" if _skip_cache else "MISS"
            return response

        return wrapper

    return decorator


async def invalidate_keys(*patterns: str) -> int:
    """失效匹配 glob 模式的缓存键。精确 key 直接 DEL，通配用 SCAN + 批量 DEL。

    业务侧自定义失效逻辑请直接调用本函数并传入业务前缀模式，不再为每个业务
    模块单独封装 ``invalidate_*`` 函数。
    """
    r = get_redis_or_none()
    if r is None:
        return 0

    total = 0
    for pattern in patterns:
        try:
            full_pattern = f"api:{pattern}"
            if "*" not in pattern and "?" not in pattern and "[" not in pattern:
                # 精确 key — 直接 DEL，无需 SCAN
                deleted = await r.delete(full_pattern)
                total += deleted
            else:
                # 通配 pattern — SCAN 用大 COUNT，收集后批量 DEL
                keys = []
                async for key in r.scan_iter(match=full_pattern, count=500):
                    keys.append(key)
                if keys:
                    deleted = await r.delete(*keys)
                    total += deleted
        except Exception:
            pass
    return total
