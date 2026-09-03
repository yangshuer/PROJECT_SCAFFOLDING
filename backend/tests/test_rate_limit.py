# -*- coding: utf-8 -*-
# @文件说明: 限流中间件单元测试（规则解析/装饰器优先级/排除路径）+ dev Redis 集成测试

import itertools

import pytest
from sanic import Sanic

from backend.config import Config
from backend.security.rate_limiter import RateLimiter, rate_limit

# Sanic 应用名全局注册，同名二次创建会报错——测试内递增保证唯一
_app_seq = itertools.count()


def _make_limiter(**overrides) -> RateLimiter:
    """构造测试用限流器（挂在一次性 app 上，不真正启动服务）"""
    params = dict(
        app=Sanic(f"test-rl-{next(_app_seq)}"),
        redis=None,
        default_requests=100,
        default_window=60,
        strategy="sliding_window",
        per_endpoint_limits={
            "/api/demo/auth/login": {"requests": 5, "window": 60},
            "/api/upload/*": {"requests": 10, "window": 60},
        },
        excluded_paths=["/health", "/api/public/*"],
        whitelisted_ips=["127.0.0.1"],
    )
    params.update(overrides)
    return RateLimiter(**params)


# ================== from_config（yaml 段解析） ==================

def test_from_config_parses_yaml_section():
    limiter = RateLimiter.from_config(Sanic(f"test-rl-cfg-{next(_app_seq)}"), getattr(Config, "rate_limit", None))
    if limiter is None:  # yaml 未配置 rate_limit 段时允许跳过
        pytest.skip("Config.rate_limit 未配置")
    assert limiter.enabled is True
    assert limiter.default_requests == 100
    assert limiter.default_window == 60
    assert limiter.strategy == "sliding_window"
    # per_endpoint_limits 从 Box 解析为 int 字典
    login_rule = limiter.per_endpoint_limits.get("/api/demo/auth/login")
    assert login_rule == {"requests": 5, "window": 60}


def test_from_config_empty_returns_none():
    assert RateLimiter.from_config(Sanic(f"test-rl-empty-{next(_app_seq)}"), None) is None
    assert RateLimiter.from_config(Sanic(f"test-rl-empty2-{next(_app_seq)}"), {}) is None


# ================== 路径匹配与规则解析 ==================

def test_excluded_path_exact_and_wildcard():
    limiter = _make_limiter()
    assert limiter._is_excluded_path("/health") is True
    assert limiter._is_excluded_path("/api/public/anything") is True
    assert limiter._is_excluded_path("/api/demo/todos") is False


def test_limit_config_exact_prefix_default():
    limiter = _make_limiter()
    assert limiter._get_limit_config("/api/demo/auth/login") == (5, 60)
    assert limiter._get_limit_config("/api/upload/avatar") == (10, 60)  # 前缀通配
    assert limiter._get_limit_config("/api/other") == (100, 60)  # 回落默认


def test_resolve_rule_decorator_wins_over_yaml():
    """@rate_limit 装饰器规则优先于 yaml per_endpoint_limits"""

    @rate_limit(requests=2, window=30)
    async def fake_handler(request):
        return None

    limiter = _make_limiter()
    # handler 自带 _rate_limit 属性 → (2, 30)，而非 yaml 的 (5, 60)
    assert limiter._resolve_rule(fake_handler, "/api/demo/auth/login") == (2, 30)
    # 无装饰器 handler → 回落 yaml 规则
    async def plain_handler(request):
        return None

    assert limiter._resolve_rule(plain_handler, "/api/demo/auth/login") == (5, 60)
    assert limiter._resolve_rule(None, "/api/other") == (100, 60)


def test_resolve_redis_without_pool_returns_none():
    """redis 未注入且共享池未初始化时返回 None（中间件据此 fail-open）"""
    limiter = _make_limiter()
    assert limiter._resolve_redis() is None


# ================== 集成：对 dev Redis 跑 Lua 脚本 ==================

@pytest.mark.integration
@pytest.mark.asyncio
async def test_sliding_window_limits_on_real_redis():
    """滑动窗口 Lua 在真实 Redis 上验证：第 6 次（限额 5）被拒并给出 Retry-After"""
    import redis.asyncio as aioredis

    url = Config.redis.url if hasattr(Config.redis, "url") else Config.redis.get("url")
    r = aioredis.from_url(url, socket_connect_timeout=2)
    try:
        await r.ping()
    except Exception:
        await r.aclose()
        pytest.skip("dev Redis 不可达，跳过集成测试")

    # 先清残留：上一次失败运行的键在 60s TTL 内会污染本次计数
    stale = [k async for k in r.scan_iter(match="rl:203.0.113.77:*")]
    if stale:
        await r.delete(*stale)

    limiter = _make_limiter(strategy="sliding_window")
    limiter.redis = r  # 注入真实客户端（生产路径由共享池延迟解析，此处直连）
    try:
        results = [
            await limiter._check_rate_limit(
                client_ip="203.0.113.77", path="/itest/login", requests=5, window=60
            )
            for _ in range(6)
        ]
        assert [x["limited"] for x in results] == [False] * 5 + [True]
        assert results[5]["retry_after"] >= 1
        # 非法来源 IP 的键避免污染：清掉本次测试键
        keys = [k async for k in r.scan_iter(match=f"{limiter.key_prefix}:203.0.113.77:*")]
        if keys:
            await r.delete(*keys)
    finally:
        await r.aclose()
