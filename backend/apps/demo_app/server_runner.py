# -*- coding: utf-8 -*-
# @文件说明: demo_app Server 启动入口 — 示例业务服务 + Nacos 服务注册

"""
demo_app 启动入口（示例业务服务）

演示一个标准 Sanic 微服务的装配方式，供新增微服务照抄：
1. 初始化 structlog 结构化日志 + request_id 链路追踪
2. 注册 Blueprint（认证 + Todo CRUD + 异步任务投递示例）
3. 接入 AuthMiddleware（JWT 鉴权）
4. 初始化共享 Redis 连接池
5. 启动 Taskiq email_broker 连接（用于投递邮件任务）
6. 向 Nacos 注册服务（demo-service），自愈重试

关闭时：注销 Nacos、关闭 Redis、关闭 broker 连接。

用法::

    cd backend
    .venv/bin/python apps/demo_app/server_runner.py
"""

import logging
import socket
import sys
import os
import faulthandler

faulthandler.enable()

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../.."))

from sanic import Sanic

from backend.config.logging import setup_logging, setup_request_tracing
from backend.config import Config

logger = logging.getLogger(__name__)


def _get_local_ip() -> str:
    """获取本机可路由 IP"""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def _cors_origins_from_config() -> list[str]:
    """从 demo_app.cors_origins 读取 CORS 允许来源。

    兼容 yaml 列表与 env 展开后的逗号串；未配置时保守回退本地 dev 前端，
    绝不放开为 "*"——回退过宽等于没配。
    """
    raw = getattr(Config, "demo_app", {}).get("cors_origins", "")
    if isinstance(raw, str):
        origins = [o.strip() for o in raw.split(",") if o.strip()]
    else:
        origins = [str(o).strip() for o in raw if str(o).strip()]
    return origins or ["http://localhost:5173", "http://localhost:5174"]


def create_app() -> Sanic:
    """创建并配置 demo_app 业务服务"""
    app = Sanic("ScaffoldDemoApp")

    # CORS（来源收敛进配置，生产显式设置 PRO_CORS_ORIGINS）
    app.config.CORS_ORIGINS = _cors_origins_from_config()
    app.config.CORS_METHODS = ["GET", "POST", "PUT", "DELETE", "OPTIONS"]
    app.config.CORS_ALLOW_HEADERS = ["Content-Type", "X-API-Key", "Authorization"]
    app.config.CORS_MAX_AGE = 86400
    app.config.KEEP_ALIVE_TIMEOUT = 30

    # 注册 Blueprint
    from backend.apps.demo_app.api.auth import bp as auth_bp
    from backend.apps.demo_app.api.todo import bp as todo_bp
    from backend.apps.demo_app.api.task_demo import bp as task_bp
    app.blueprint(auth_bp)
    app.blueprint(todo_bp)
    app.blueprint(task_bp)

    # 请求追踪（request_id 注入 + access log 治理）
    setup_request_tracing(app)

    # ================== 速率限制中间件 ==================
    # 从 yaml 顶层 rate_limit 段构造（Redis 检查时从共享池延迟获取，不可用 fail-open）
    from backend.security.rate_limiter import RateLimiter

    if RateLimiter.from_config(app, getattr(Config, "rate_limit", None)) is None:
        logger.info("rate_limit 未配置，跳过限流中间件")

    # ================== 共享 Redis 连接池 ==================
    @app.before_server_start
    async def init_shared_redis(app):
        from backend.core.cache.redis_pool import init_redis_pool
        await init_redis_pool()
        logger.info("Shared Redis pool initialized")

    @app.before_server_stop
    async def close_shared_redis(app):
        from backend.core.cache.redis_pool import close_redis_pool
        await close_redis_pool()

    # ================== Taskiq Broker (email_broker) ==================
    @app.before_server_start
    async def startup_taskiq_broker(app):
        """启动 Taskiq email_broker 连接（用于投递邮件任务）"""
        try:
            from backend.apps.async_task import email_broker
            await email_broker.startup()
            logger.info("Taskiq email_broker started")
        except Exception as e:
            logger.warning(f"Taskiq email_broker startup failed (non-fatal): {e}")

    @app.before_server_stop
    async def shutdown_taskiq_broker(app):
        try:
            from backend.apps.async_task import email_broker
            await email_broker.shutdown()
            logger.info("Taskiq email_broker shut down")
        except Exception:
            pass

    # ================== AuthMiddleware ==================
    @app.before_server_start
    async def setup_auth(app):
        """接入认证中间件（JWT + API Key）"""
        security_cfg = getattr(Config, "security", {})
        if not security_cfg:
            return

        from backend.security.auth import AuthMiddleware

        # 提取配置（兼容 Box 对象与普通 dict）
        if hasattr(security_cfg, "get"):
            api_keys_cfg = security_cfg.get("api_keys", [])
            jwt_cfg = security_cfg.get("jwt", {})
            jwt_secret = jwt_cfg.get("secret")
            jwt_algorithm = jwt_cfg.get("algorithm", "HS256")
            excluded = security_cfg.get("excluded_paths", [])
        else:
            api_keys_cfg = getattr(security_cfg, "api_keys", [])
            jwt_obj = getattr(security_cfg, "jwt", {})
            jwt_secret = getattr(jwt_obj, "secret", None)
            jwt_algorithm = getattr(jwt_obj, "algorithm", "HS256")
            excluded = list(getattr(security_cfg, "excluded_paths", []))

        api_keys = []
        for k in api_keys_cfg:
            api_keys.append({
                "name": k.get("name") if hasattr(k, "get") else getattr(k, "name", ""),
                "key": k.get("key") if hasattr(k, "get") else getattr(k, "key", ""),
                "permissions": k.get("permissions", []) if hasattr(k, "get") else getattr(k, "permissions", []),
            })

        # demo_app 公开端点（与 security.excluded_paths 一致；此处再显式声明便于阅读）
        public_paths = [
            "/api/demo/auth/register",
            "/api/demo/auth/login",
            "/api/demo/auth/refresh-token",
        ]
        all_excluded = list(excluded) + public_paths

        auth = AuthMiddleware(
            app=app,
            api_keys=api_keys,
            jwt_secret=jwt_secret,
            jwt_algorithm=jwt_algorithm,
            excluded_paths=all_excluded,
            enabled=True,
        )
        app.ctx.auth_middleware = auth
        logger.info("demo_app AuthMiddleware 已启用")

    # ================== 健康检查 ==================
    @app.get("/health")
    async def health(request):
        from sanic.response import json as sanic_json

        # 附带 Redis 连接池诊断（兑现 redis_pool.get_pool_stats 的监控用途）
        from backend.core.cache.redis_pool import get_pool_stats

        return sanic_json(
            {"status": "ok", "service": "scaffold-demo-app", "redis_pool": get_pool_stats()}
        )

    # ================== Nacos 服务注册/注销 ==================
    @app.before_server_start
    async def register_to_nacos(app):
        from backend.apps.demo_app.config import NACOS_REGISTRATION

        if not NACOS_REGISTRATION:
            logger.info("Nacos registration not configured, skipping")
            return

        try:
            from backend.general.nacos_client import get_nacos_http_client

            nacos = await get_nacos_http_client()
            ip = NACOS_REGISTRATION.get("ip") or _get_local_ip()
            from backend.apps.demo_app.config import SERVER_PORT

            await nacos.ensure_registered(
                service_name=NACOS_REGISTRATION.get("service_name", "demo-service"),
                ip=ip,
                port=SERVER_PORT,
                group_name=NACOS_REGISTRATION.get("group_name"),
                cluster_name=NACOS_REGISTRATION.get("cluster_name", "DEFAULT"),
                weight=NACOS_REGISTRATION.get("weight", 1.0),
                metadata={"version": NACOS_REGISTRATION.get("version", "1.0.0")},
            )
        except Exception as e:
            logger.warning(f"Nacos registration failed (non-fatal): {e}")

    @app.before_server_stop
    async def deregister_from_nacos(app):
        from backend.apps.demo_app.config import NACOS_REGISTRATION

        if not NACOS_REGISTRATION:
            return

        try:
            from backend.general.nacos_client import get_nacos_http_client, close_nacos_http_client

            nacos = await get_nacos_http_client()
            ip = NACOS_REGISTRATION.get("ip") or _get_local_ip()
            from backend.apps.demo_app.config import SERVER_PORT

            await nacos.stop_all_heartbeats()
            await nacos.deregister_service(
                service_name=NACOS_REGISTRATION.get("service_name", "demo-service"),
                ip=ip,
                port=SERVER_PORT,
                group_name=NACOS_REGISTRATION.get("group_name"),
            )
            await close_nacos_http_client()
            logger.info("Nacos deregistration: demo-service")
        except Exception as e:
            logger.warning(f"Nacos deregistration failed (non-fatal): {e}")

    return app


if __name__ == "__main__":
    setup_logging()

    from backend.apps.demo_app.config import SERVER_HOST, SERVER_PORT, SERVER_DEBUG

    import structlog
    slogger = structlog.get_logger("demo_app_server")
    slogger.info("Starting Scaffold Demo App", host=SERVER_HOST, port=SERVER_PORT, debug=SERVER_DEBUG)

    app = create_app()
    app.run(host=SERVER_HOST, port=SERVER_PORT, debug=SERVER_DEBUG, single_process=True)
