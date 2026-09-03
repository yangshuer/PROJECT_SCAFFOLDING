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


def make_cache_key(key_prefix: str, key_parts: dict) -> str:
    """缓存键派生（唯一入口）。写键与失效模式都从这里出发，杜绝两处手工拼装拼错。"""
    sorted_items = sorted(key_parts.items())
    args_str = ":".join(f"{k}={v}" for k, v in sorted_items if v is not None)
    if len(args_str) > 200:
        args_str = hashlib.md5(args_str.encode()).hexdigest()
    return f"api:{key_prefix}:{args_str}"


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

                cache_key = make_cache_key(key_prefix, key_parts)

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

    注意：patterns 不含 ``api:`` 前缀（本函数内部统一添加）。
    业务侧优先使用 :func:`invalidate_for`（与写键同源派生模式），
    仅在模式无法用 key_parts 表达时才手工拼 pattern 传本函数。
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


def _invalidation_pattern(key_prefix: str, key_parts: dict) -> str:
    """由同一 join 逻辑派生失效模式（不含 ``api:`` 前缀，由 invalidate_keys 统一添加）。

    独立成纯函数是为了让「写键与失效模式永不相撞」可被单测直接断言。
    """
    sorted_items = sorted(key_parts.items())
    args_str = ":".join(f"{k}={v}" for k, v in sorted_items if v is not None)
    return f"{key_prefix}:{args_str}*"


async def invalidate_for(key_prefix: str, **key_parts) -> int:
    """按缓存键字段失效（写后失效的推荐入口）。

    模式由 :func:`make_cache_key` 的同一 join 逻辑派生并追加 ``*``，
    写键与失效天然同源——历史 bug 正是调用方手工拼 ``user_id=<id>:*``
    多了一个冒号导致永不匹配。

    边界：
    - 字段按字母序 join，部分字段失效仅匹配「给定字段恰好构成键前缀」的键
      （如单传 ``user_id`` 即命中该用户的全部键；若键还有排序更靠前的字段则不命中）；
    - 键字符串超过 200 字符会触发 md5 收敛，失效模式无法匹配（常规键不会触发）。
    """
    return await invalidate_keys(_invalidation_pattern(key_prefix, key_parts))
