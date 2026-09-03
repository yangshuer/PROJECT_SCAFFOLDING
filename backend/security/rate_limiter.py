# -*- coding: utf-8 -*-
# @时间: 2026-03-21
# @开发者: yangshuer
# @文件说明:
"""
API 速率限制中间件

基于 Redis 实现分布式速率限制，支持多种限制策略:
1. 固定窗口 (Fixed Window)
2. 滑动窗口 (Sliding Window)
3. 令牌桶 (Token Bucket)

使用示例:
    from security.rate_limiter import RateLimiter, rate_limit

    # 注册中间件
    limiter = RateLimiter(app, redis_client, config)

    # 在路由上使用装饰器
    @app.route("/api/expensive")
    @rate_limit(requests=10, window=60)
    async def expensive_operation(request):
        return {"result": "data"}
"""
import logging
import time
from typing import Optional, Dict, Any, Callable, List
from functools import wraps

from sanic import Request, Sanic
from sanic.response import json
from redis.asyncio import Redis

logger = logging.getLogger(__name__)


class RateLimitExceeded(Exception):
    """速率限制超出"""
    pass


class RateLimiter:
    """
    速率限制中间件

    基于 Redis 实现分布式速率限制，支持多实例部署

    配置示例 (config.yaml):
        rate_limit:
          enabled: true
          default_requests: 100      # 默认每分钟请求数
          default_window: 60         # 默认窗口大小（秒）
          strategy: "sliding_window" # 固定窗口 | 滑动窗口
          key_prefix: "rl"           # Redis key 前缀
          excluded_paths:
            - "/health"
            - "/metrics"
          whitelisted_ips:
            - "127.0.0.1"
          per_endpoint_limits:
            "/api/auth/login": {requests: 5, window: 60}
            "/api/upload": {requests: 10, window: 60}
    """

    def __init__(
        self,
        app: Sanic,
        redis: Optional[Redis] = None,
        default_requests: int = 100,
        default_window: int = 60,
        strategy: str = "sliding_window",
        key_prefix: str = "rl",
        excluded_paths: Optional[List[str]] = None,
        whitelisted_ips: Optional[List[str]] = None,
        per_endpoint_limits: Optional[Dict[str, Dict[str, int]]] = None,
        enabled: bool = True
    ):
        """
        初始化速率限制中间件

        Args:
            app: Sanic 应用实例
            redis: Redis 客户端实例；传 None 则在每次检查时从共享连接池
                （core.cache.redis_pool）延迟获取——服务可在 create_app 阶段
                构造本中间件而不必等池初始化完成，池未就绪时 fail-open
            default_requests: 默认请求数限制
            default_window: 默认窗口大小（秒）
            strategy: 限制策略 (fixed_window | sliding_window)
            key_prefix: Redis key 前缀
            excluded_paths: 排除限制的路径列表
            whitelisted_ips: IP 白名单
            per_endpoint_limits: 每个端点的限制配置
            enabled: 是否启用速率限制
        """
        self.app = app
        self.redis = redis
        self.default_requests = default_requests
        self.default_window = default_window
        self.strategy = strategy
        self.key_prefix = key_prefix
        self.excluded_paths = excluded_paths or ["/health", "/metrics"]
        self.whitelisted_ips = set(whitelisted_ips or ["127.0.0.1"])
        self.per_endpoint_limits = per_endpoint_limits or {}
        self.enabled = enabled

        # Lua 脚本：滑动窗口限流
        # 成员名必须唯一：同一毫秒内 now 相同、Redis Lua 未播种时 math.random 序列
        # 确定，仅靠随机后缀会导致 ZADD 幂等（同毫秒突发被合并成 1 次计数）——
        # 因此把窗口内当前计数拼进成员名
        self._sliding_window_script = """
        local key = KEYS[1]
        local window = tonumber(ARGV[1])
        local limit = tonumber(ARGV[2])
        local now = tonumber(ARGV[3])

        -- 移除过期的请求记录
        redis.call('ZREMRANGEBYSCORE', key, 0, now - window * 1000)

        -- 获取当前窗口内的请求数
        local count = redis.call('ZCARD', key)

        if count < limit then
            -- 添加当前请求
            redis.call('ZADD', key, now, now .. '-' .. count .. '-' .. math.random())
            redis.call('EXPIRE', key, window)
            return {count + 1, limit, 0}
        else
            -- 计算重试等待时间
            local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
            local retry_after = 0
            if oldest[2] then
                retry_after = math.ceil((tonumber(oldest[2]) + window * 1000 - now) / 1000)
            end
            -- 返回 count+1 使 Python 侧 current > limit 判定成立
            -- （与固定窗口的 INCR 后计数语义一致）
            return {count + 1, limit, retry_after}
        end
        """

        # Lua 脚本：固定窗口限流
        self._fixed_window_script = """
        local key = KEYS[1]
        local window = tonumber(ARGV[1])
        local limit = tonumber(ARGV[2])

        local count = redis.call('INCR', key)

        if count == 1 then
            redis.call('EXPIRE', key, window)
        end

        local ttl = redis.call('TTL', key)
        return {count, limit, ttl}
        """

        # 注册中间件
        if self.enabled:
            self._register_middleware()
            logger.info(
                f"速率限制中间件已启用 - "
                f"strategy={strategy}, "
                f"default={default_requests}/{default_window}s, "
                f"endpoints={len(per_endpoint_limits or {})}"
            )
        else:
            logger.warning("速率限制中间件已禁用")

    @classmethod
    def from_config(cls, app: Sanic, config) -> Optional["RateLimiter"]:
        """从 yaml 顶层 ``rate_limit:`` 段构造（Box 或 dict 均可）。

        服务挂载的推荐入口——挂载侧一行完成::

            RateLimiter.from_config(app, getattr(Config, "rate_limit", None))

        config 为空（未配置该段）时返回 None，调用方跳过即可。
        """
        if not config:
            return None

        def _get(key, default=None):
            if hasattr(config, "get"):
                return config.get(key, default)
            return getattr(config, key, default)

        per_endpoint: Dict[str, Dict[str, int]] = {}
        raw_per = _get("per_endpoint_limits", {}) or {}
        for path, rule in raw_per.items():
            rule_dict = rule.to_dict() if hasattr(rule, "to_dict") else dict(rule)
            per_endpoint[path] = {
                "requests": int(rule_dict["requests"]),
                "window": int(rule_dict["window"]),
            }

        return cls(
            app=app,
            redis=None,  # 检查时从共享池延迟获取
            enabled=bool(_get("enabled", True)),
            default_requests=int(_get("default_requests", 100)),
            default_window=int(_get("default_window", 60)),
            strategy=_get("strategy", "sliding_window"),
            key_prefix=_get("key_prefix", "rl"),
            excluded_paths=list(_get("excluded_paths", ["/health", "/metrics"])),
            whitelisted_ips=list(_get("whitelisted_ips", [])),
            per_endpoint_limits=per_endpoint,
        )

    def _resolve_rule(self, handler, path: str) -> tuple:
        """解析路径适用的限流规则。

        优先级：``@rate_limit`` 装饰器（handler 的 ``_rate_limit`` 属性）>
        per_endpoint_limits（精确/前缀匹配）> 默认值。
        """
        rule = getattr(handler, "_rate_limit", None)
        if rule:
            return int(rule["requests"]), int(rule["window"])
        return self._get_limit_config(path)

    def _resolve_redis(self) -> Optional[Redis]:
        """获取本次检查用的 Redis 客户端；池未就绪返回 None（fail-open）。"""
        if self.redis is not None:
            return self.redis
        from backend.core.cache.redis_pool import get_redis_or_none

        return get_redis_or_none()

    def _register_middleware(self):
        """注册 Sanic 中间件"""

        @self.app.middleware("request")
        async def rate_limit_middleware(request: Request):
            # 检查是否在排除路径中
            if self._is_excluded_path(request.path):
                return

            # 检查 IP 白名单
            client_ip = self._get_client_ip(request)
            if client_ip in self.whitelisted_ips:
                return

            # 装饰器规则优先于 yaml per_endpoint_limits
            handler = getattr(getattr(request, "route", None), "handler", None)
            requests, window = self._resolve_rule(handler, request.path)

            # 延迟获取 Redis；未就绪直接放行（fail-open，不因限流组件阻断业务）
            redis_client = self._resolve_redis()
            if redis_client is None:
                return

            # 执行限流检查
            try:
                result = await self._check_rate_limit(
                    client_ip=client_ip,
                    path=request.path,
                    requests=requests,
                    window=window
                )

                # 设置响应头
                request.ctx.rate_limit = {
                    "limit": requests,
                    "remaining": max(0, requests - result["current"]),
                    "reset": result["reset_at"]
                }

                if result["limited"]:
                    return json(
                        {
                            "error": "Too Many Requests",
                            "message": f"请求过于频繁，请在 {result['retry_after']} 秒后重试",
                            "retry_after": result["retry_after"]
                        },
                        status=429,
                        headers={
                            "X-RateLimit-Limit": str(requests),
                            "X-RateLimit-Remaining": "0",
                            "X-RateLimit-Reset": str(result["reset_at"]),
                            "Retry-After": str(result["retry_after"])
                        }
                    )

            except Exception as e:
                logger.error(f"速率限制检查失败: {e}")
                # 限流失败时不阻止请求（fail-open）

        @self.app.middleware("response")
        async def add_rate_limit_headers(request: Request, response):
            """添加速率限制响应头"""
            if hasattr(request.ctx, "rate_limit"):
                rl = request.ctx.rate_limit
                response.headers["X-RateLimit-Limit"] = str(rl["limit"])
                response.headers["X-RateLimit-Remaining"] = str(rl["remaining"])
                response.headers["X-RateLimit-Reset"] = str(rl["reset"])

    def _is_excluded_path(self, path: str) -> bool:
        """检查路径是否在排除列表中"""
        for excluded in self.excluded_paths:
            if excluded.endswith("*"):
                prefix = excluded[:-1]
                if path.startswith(prefix):
                    return True
            elif path == excluded:
                return True
        return False

    def _get_client_ip(self, request: Request) -> str:
        """获取客户端 IP

        注意：X-Forwarded-For / X-Real-IP 直接信任请求头。服务直接暴露时
        客户端可伪造这两个头绕过限流计数；置于可信反代之后则语义正确。
        脚手架默认经 gateway/nginx 前置，如需直连公网请自行收敛此逻辑。
        """
        # 优先从代理头获取
        forwarded = request.headers.get("X-Forwarded-For")
        if forwarded:
            return forwarded.split(",")[0].strip()

        real_ip = request.headers.get("X-Real-IP")
        if real_ip:
            return real_ip

        return request.ip or "unknown"

    def _get_limit_config(self, path: str) -> tuple:
        """获取路径对应的限制配置"""
        # 检查精确匹配
        if path in self.per_endpoint_limits:
            config = self.per_endpoint_limits[path]
            return config["requests"], config["window"]

        # 检查前缀匹配
        for endpoint, config in self.per_endpoint_limits.items():
            if endpoint.endswith("*"):
                prefix = endpoint[:-1]
                if path.startswith(prefix):
                    return config["requests"], config["window"]

        return self.default_requests, self.default_window

    async def _check_rate_limit(
        self,
        client_ip: str,
        path: str,
        requests: int,
        window: int
    ) -> Dict[str, Any]:
        """
        检查速率限制

        Args:
            client_ip: 客户端 IP
            path: 请求路径
            requests: 请求数限制
            window: 窗口大小（秒）

        Returns:
            检查结果
        """
        r = self._resolve_redis()
        if r is None:
            # 池未就绪——按未限流放行（与中间件 fail-open 语义一致）
            return {"current": 0, "limit": requests, "limited": False,
                    "retry_after": 0, "reset_at": int(time.time()) + window}

        key = f"{self.key_prefix}:{client_ip}:{path}"
        now = int(time.time() * 1000)

        if self.strategy == "sliding_window":
            result = await r.eval(
                self._sliding_window_script,
                1,
                key,
                window,
                requests,
                now
            )
            current, limit, retry_after = int(result[0]), int(result[1]), int(result[2])
            reset_at = int((now + window * 1000) / 1000)

        else:  # fixed_window
            result = await r.eval(
                self._fixed_window_script,
                1,
                key,
                window,
                requests
            )
            current, limit, ttl = int(result[0]), int(result[1]), int(result[2])
            retry_after = ttl if current > limit else 0
            reset_at = int(time.time()) + ttl

        return {
            "current": current,
            "limit": limit,
            "limited": current > limit,
            "retry_after": retry_after,
            "reset_at": reset_at
        }


def rate_limit(requests: int = 100, window: int = 60, key: Optional[str] = None):
    """
    速率限制装饰器

    用于对特定路由设置自定义速率限制

    Args:
        requests: 请求数限制
        window: 窗口大小（秒）
        key: 自定义 key（默认使用 IP）

    使用示例:
        @app.route("/api/login")
        @rate_limit(requests=5, window=60)
        async def login(request):
            return {"token": "xxx"}
    """
    def decorator(f: Callable):
        @wraps(f)
        async def decorated_function(request: Request, *args, **kwargs):
            # 装饰器标记，由中间件处理
            # 这里可以添加额外的自定义逻辑
            return await f(request, *args, **kwargs)

        # 存储限制配置
        decorated_function._rate_limit = {
            "requests": requests,
            "window": window,
            "key": key
        }
        return decorated_function
    return decorator


class TokenBucket:
    """
    令牌桶算法实现

    适用于需要平滑限流的场景

    使用示例:
        bucket = TokenBucket(redis, capacity=100, refill_rate=10)
        allowed = await bucket.consume("user:123", tokens=1)
    """

    def __init__(
        self,
        redis: Redis,
        capacity: int,
        refill_rate: float,
        key_prefix: str = "tb"
    ):
        """
        初始化令牌桶

        Args:
            redis: Redis 客户端
            capacity: 桶容量
            refill_rate: 令牌填充速率（令牌/秒）
            key_prefix: Redis key 前缀
        """
        self.redis = redis
        self.capacity = capacity
        self.refill_rate = refill_rate
        self.key_prefix = key_prefix

        self._script = """
        local key = KEYS[1]
        local capacity = tonumber(ARGV[1])
        local rate = tonumber(ARGV[2])
        local tokens = tonumber(ARGV[3])
        local now = tonumber(ARGV[4])

        local bucket = redis.call('HMGET', key, 'tokens', 'last_update')
        local current_tokens = tonumber(bucket[1]) or capacity
        local last_update = tonumber(bucket[2]) or now

        -- 计算新令牌数
        local elapsed = now - last_update
        local new_tokens = math.min(capacity, current_tokens + elapsed * rate)

        if new_tokens >= tokens then
            new_tokens = new_tokens - tokens
            redis.call('HMSET', key, 'tokens', new_tokens, 'last_update', now)
            redis.call('EXPIRE', key, 3600)
            return {1, new_tokens}
        else
            return {0, new_tokens}
        end
        """

    async def consume(
        self,
        identifier: str,
        tokens: int = 1
    ) -> bool:
        """
        消费令牌

        Args:
            identifier: 标识符（如用户 ID）
            tokens: 需要消费的令牌数

        Returns:
            是否成功消费
        """
        key = f"{self.key_prefix}:{identifier}"
        now = int(time.time())

        result = await self.redis.eval(
            self._script,
            1,
            key,
            self.capacity,
            self.refill_rate,
            tokens,
            now
        )

        return int(result[0]) == 1
