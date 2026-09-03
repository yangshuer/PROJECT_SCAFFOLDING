# -*- coding: utf-8 -*-
# @文件说明: Gateway Server 启动入口 — 反向代理网关 + Nacos 服务注册

"""
Gateway API 网关服务

职责:
1. 接收所有客户端请求
2. 通过 Nacos 发现上游业务服务实例
3. 负载均衡 + 失败重试转发请求
4. 透传 SSE 流式响应（保留能力，示例 demo 未启用）

启动时自动:
1. 初始化 structlog 结构化日志 + request_id 链路追踪
2. 向 Nacos 注册网关服务（ensure_registered 自愈重试）
3. 初始化 ServiceClient (服务发现 + 负载均衡)

关闭时自动:
1. 从 Nacos 注销服务
2. 关闭 ServiceClient 连接池
3. 关闭 Nacos 客户端

路由: 默认 ``/api/demo/<path>`` → demo-service（由 config 的 gateway.proxy.routes 驱动）。
新增业务服务时，在 yaml 的 routes 增加前缀→服务名映射，并在此追加一条 @app.route。

用法::

    cd backend
    .venv/bin/python apps/gateway/server_runner.py
"""

import logging
import os
import socket
import sys
import faulthandler

faulthandler.enable()

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../.."))

from sanic import Sanic
from sanic.exceptions import SanicException
from sanic.response import HTTPResponse, json as sanic_json, ResponseStream

from backend.config.logging import setup_logging, setup_request_tracing
from backend.config import Config

logger = logging.getLogger(__name__)


def _get_local_ip() -> str:
    """获取本机可路由 IP (非 127.0.0.1)"""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


# 需要转发的请求头 (key 小写匹配，HTTP header name 不区分大小写)。
# 脚手架只保留通用业务头；若上游需要原始字节验签，按需在此追加对应的验签头，
# 并保持 _http_proxy_request 用 request.body 透传。
FORWARD_HEADERS = {
    "x-api-key", "authorization", "content-type",
    "x-request-id", "accept",
}


def _cors_origins_from_config() -> list[str]:
    """从 gateway.cors_origins 读取 CORS 允许来源。

    兼容 yaml 列表与 env 展开后的逗号串；未配置时保守回退本地 dev 前端，
    绝不放开为 "*"——回退过宽等于没配。
    """
    raw = getattr(Config, "gateway", {}).get("cors_origins", "")
    if isinstance(raw, str):
        origins = [o.strip() for o in raw.split(",") if o.strip()]
    else:
        origins = [str(o).strip() for o in raw if str(o).strip()]
    return origins or ["http://localhost:5173", "http://localhost:5174"]


def create_app() -> Sanic:
    """创建并配置 Gateway Sanic 应用"""
    app = Sanic("ScaffoldGatewayServer")

    # CORS（来源收敛进配置，生产显式设置 PRO_CORS_ORIGINS）
    app.config.CORS_ORIGINS = _cors_origins_from_config()
    app.config.CORS_METHODS = ["GET", "POST", "PUT", "DELETE", "OPTIONS"]
    app.config.CORS_ALLOW_HEADERS = ["Content-Type", "X-API-Key", "Authorization"]
    app.config.CORS_MAX_AGE = 86400
    app.config.KEEP_ALIVE_TIMEOUT = 30

    # HTTP 超时：保留 SSE 流式透传能力（默认 RESPONSE_TIMEOUT=60s 会截断长流）。
    # 示例 demo 不使用 SSE，此值留作未来扩展。WebSocket 被 Sanic 禁用超时，不受影响。
    _stream_http_timeout = 210
    app.config.REQUEST_TIMEOUT = _stream_http_timeout
    app.config.RESPONSE_TIMEOUT = _stream_http_timeout

    # 自定义错误处理: 记录请求路径和状态码，便于排查 404/405 等错误
    @app.exception(Exception)
    async def _handle_error(request, exception):
        if isinstance(exception, SanicException):
            status = exception.status_code
        else:
            status = 500
        logger.warning(
            "Gateway error response",
            extra={
                "method": request.method,
                "path": request.path,
                "status": status,
                "client_ip": request.remote_addr,
                "exception": str(exception),
            },
        )
        if isinstance(exception, SanicException):
            return sanic_json({"error": exception.__class__.__name__, "detail": str(exception)}, status=status)
        return sanic_json({"error": "InternalServerError"}, status=500)

    # 请求追踪
    setup_request_tracing(app)

    # ================== 速率限制中间件（边缘防护） ==================
    # 网关层的全局/per-endpoint 限流，与下游服务各自独立计数（纵深防御）。
    # Redis 池见下方生命周期钩子；池不可用时 fail-open，不阻断转发。
    from backend.security.rate_limiter import RateLimiter

    if RateLimiter.from_config(app, getattr(Config, "rate_limit", None)) is None:
        logger.info("rate_limit 未配置，跳过限流中间件")

    # ================== Redis 连接池（限流依赖） ==================
    @app.before_server_start
    async def init_gateway_redis(app):
        try:
            from backend.core.cache.redis_pool import init_redis_pool
            await init_redis_pool()
            logger.info("Gateway Redis pool initialized (for rate limiting)")
        except Exception as e:
            # 限流组件自身不阻断网关启动；池失败时中间件 fail-open
            logger.warning(f"Gateway Redis pool init failed (non-fatal, rate limit degraded): {e}")

    @app.before_server_stop
    async def close_gateway_redis(app):
        from backend.core.cache.redis_pool import close_redis_pool
        await close_redis_pool()

    # 代理配置
    proxy_cfg = getattr(Config, "gateway", {}).get("proxy", {})
    target_service = proxy_cfg.get("target_service", "demo-service")
    proxy_timeout = proxy_cfg.get("timeout", 180)
    # 路由映射: URL 前缀 → Nacos 服务名
    route_map = proxy_cfg.get("routes", {})
    if hasattr(route_map, "to_dict"):
        route_map = route_map.to_dict()

    # ================== 健康检查 ==================

    @app.get("/health")
    async def health(request):
        """网关健康检查 + 上游可达性探测"""
        try:
            from backend.apps.gateway.service_client import get_service_client
            client = await get_service_client()
            status, _, _ = await client.call_proxy(
                target_service, "/health", method="GET", timeout=5,
            )
            upstream = "ok" if status == 200 else f"http_{status}"
        except Exception:
            upstream = "unreachable"

        code = 200 if upstream == "ok" else 503
        return sanic_json(
            {
                "status": "ok" if upstream == "ok" else "degraded",
                "service": "scaffold-gateway",
                "upstream": {target_service: upstream},
            },
            status=code,
        )

    # ================== 通用代理 ==================

    async def _proxy_to_service(service_name: str, upstream_path: str, request, streaming_suffix: str = ""):
        """通用代理: 转发请求到指定服务。

        streaming_suffix 非空时，若 upstream_path 以该后缀结尾则按 SSE 流式透传
        （保留能力，示例 demo 不传）。其余走普通 JSON 透传，body 用原始字节以兼容
        未来需要逐字节验签的上游。
        """
        from backend.apps.gateway.service_client import get_service_client

        forward_headers = {
            k: v for k, v in request.headers.items()
            if k.lower() in FORWARD_HEADERS
        }
        # 注入网关侧 request_id（由 setup_request_tracing 提取/生成），使下游服务
        # 与网关共享同一链路 ID——客户端未带时由网关生成统一分发，带了则以网关侧为准
        rid = getattr(request.ctx, "request_id", "")
        if rid:
            forward_headers["x-request-id"] = rid
        params = dict(request.args) if request.args else None
        is_streaming = (
            request.method == "POST"
            and streaming_suffix
            and upstream_path.endswith(streaming_suffix)
        )

        client = await get_service_client()

        if is_streaming:
            # 先打开上游连接，检查 status 再决定是否提交 SSE
            try:
                conn = await client.open_stream(
                    service_name=service_name,
                    path=upstream_path,
                    method=request.method,
                    data=request.body,
                    headers=forward_headers,
                    params=params,
                    timeout=proxy_timeout,
                )
            except Exception as e:
                logger.error(f"流式代理连接失败 [{service_name} {upstream_path}]: {e}")
                return sanic_json(
                    {"error": "Bad Gateway", "detail": str(e)},
                    status=502,
                )

            # 非 200 → 返回原始 HTTP 状态码（如 401 可触发前端 token 刷新）
            if conn.status != 200:
                body = await conn.read_body()
                ct = conn.headers.get("Content-Type", "application/json")
                return HTTPResponse(body=body, status=conn.status, content_type=ct)

            async def _stream_proxy(response):
                try:
                    async for chunk in conn.iter_chunks():
                        await response.write(chunk)
                except Exception as e:
                    logger.error(f"SSE 代理错误: {e}")
                    error_msg = str(e).replace('"', '\\"')
                    try:
                        await response.write(
                            f'data: {{"type": "error", "message": "Gateway proxy error: {error_msg}"}}\n\n'.encode()
                        )
                    except Exception:
                        logger.debug("下游连接已断，无法写入 SSE error 帧")
                finally:
                    await conn.close()

            return ResponseStream(
                _stream_proxy,
                content_type="text/event-stream",
                headers={
                    "Cache-Control": "no-cache",
                    "Connection": "keep-alive",
                    "X-Accel-Buffering": "no",
                },
            )
        else:
            try:
                status, resp_headers, body = await client.call_proxy(
                    service_name=service_name,
                    path=upstream_path,
                    method=request.method,
                    data=request.body if request.method in ("POST", "PUT") else None,
                    headers=forward_headers,
                    params=params,
                    timeout=proxy_timeout,
                )
                # 透传上游响应头（如 X-Cache），剥离 hop-by-hop 头——它们属于
                # 连接层语义，代理不应转发（RFC 7230 §6.1）
                hop_by_hop = {
                    "connection", "keep-alive", "proxy-authenticate",
                    "proxy-authorization", "te", "trailers",
                    "transfer-encoding", "upgrade",
                }
                headers = {
                    k: v for k, v in resp_headers.items()
                    if k.lower() not in hop_by_hop
                }
                content_type = headers.pop("Content-Type", "application/json")
                return HTTPResponse(
                    body=body,
                    status=status,
                    content_type=content_type,
                    headers=headers,
                )
            except Exception as e:
                logger.error(f"代理请求失败 [{service_name} {upstream_path}]: {e}")
                return sanic_json(
                    {"error": "Bad Gateway", "detail": str(e)},
                    status=502,
                )

    # ================== 代理路由 ==================
    # 默认示例路由：/api/demo/* → demo-service。
    # 新增业务服务：① yaml gateway.proxy.routes 加 "前缀": "服务名"；② 这里追加一条 @app.route。

    @app.route("/api/demo/<path:path>", methods=["GET", "POST", "PUT", "DELETE"])
    async def proxy_demo(request, path: str):
        """代理所有 /api/demo/* 请求到 demo-service"""
        svc = route_map.get("/api/demo", "demo-service")
        return await _proxy_to_service(svc, f"/api/demo/{path}", request)

    # ================== Nacos 服务注册/注销 ==================

    @app.before_server_start
    async def register_to_nacos(app):
        """服务启动时注册到 Nacos

        多 worker 模式下，只在 worker 0 执行注册和心跳，避免重复注册和心跳竞争。
        Sanic spawn 模式下通过进程名判断。
        """
        reg_config = getattr(Config, "gateway", {}).get("nacos_registration", {})
        if not reg_config:
            logger.info("Nacos registration not configured, skipping")
            return

        # 多 worker 模式: 只让 worker 0 注册和心跳
        import multiprocessing
        is_primary = multiprocessing.current_process().name.startswith("Sanic-Server-0") or multiprocessing.current_process().name == "MainProcess"

        try:
            from backend.general.nacos_client import get_nacos_http_client

            nacos = await get_nacos_http_client()
            ip = reg_config.get("ip") or _get_local_ip()
            port = Config.gateway.server.get("port", 8080)

            if not is_primary:
                logger.info(f"非 primary worker，跳过 Nacos 注册 (pid={os.getpid()})")
                return

            await nacos.ensure_registered(
                service_name=reg_config.get("service_name", "gateway-service"),
                ip=ip,
                port=port,
                group_name=reg_config.get("group_name"),
                cluster_name=reg_config.get("cluster_name", "DEFAULT"),
                weight=reg_config.get("weight", 1.0),
                metadata={
                    "version": reg_config.get("version", "1.0.0"),
                    "env": os.getenv("SERVER_START_MODE", "dev"),
                },
            )
        except Exception as e:
            logger.warning(f"Nacos registration failed (non-fatal): {e}")

    @app.before_server_stop
    async def deregister_from_nacos(app):
        """服务关闭时从 Nacos 注销"""
        reg_config = getattr(Config, "gateway", {}).get("nacos_registration", {})
        if not reg_config:
            return

        try:
            import asyncio

            # 停止心跳
            from backend.general.nacos_client import get_nacos_http_client, close_nacos_http_client

            nacos = await get_nacos_http_client()
            await nacos.stop_all_heartbeats()

            # 带超时注销，避免 shutdown 时 event loop 关闭导致异常
            ip = reg_config.get("ip") or _get_local_ip()
            port = Config.gateway.server.get("port", 8080)

            try:
                ok = await asyncio.wait_for(
                    nacos.deregister_service(
                        service_name=reg_config.get("service_name", "gateway-service"),
                        ip=ip,
                        port=port,
                        group_name=reg_config.get("group_name"),
                    ),
                    timeout=3.0,
                )
                if ok:
                    logger.info(f"Nacos deregistration successful: gateway-service@{ip}:{port}")
            except (asyncio.TimeoutError, asyncio.CancelledError):
                logger.warning("Nacos deregistration skipped (shutdown in progress)")

            # 关闭 ServiceClient
            from backend.apps.gateway.service_client import close_service_client
            try:
                await asyncio.wait_for(close_service_client(), timeout=2.0)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                pass

            try:
                await asyncio.wait_for(close_nacos_http_client(), timeout=2.0)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                pass
        except Exception as e:
            logger.warning(f"Nacos deregistration failed (non-fatal): {e}")

    return app


if __name__ == "__main__":
    setup_logging()

    gateway_cfg = Config.get("gateway", {})
    server_cfg = gateway_cfg.get("server", {})
    host = server_cfg.get("host", "0.0.0.0")
    port = server_cfg.get("port", 8080)
    debug = server_cfg.get("debug", True)
    workers = server_cfg.get("workers", 1)

    import structlog
    slogger = structlog.get_logger("gateway_server")
    slogger.info("Starting Scaffold Gateway Server", host=host, port=port, debug=debug, workers=workers)

    if workers > 1:
        from sanic.worker.loader import AppLoader
        app = create_app()
        app.prepare(host=host, port=port, workers=workers, debug=debug)
        app_loader = AppLoader(factory=create_app)
        Sanic.serve(primary=app, app_loader=app_loader)
    else:
        app = create_app()
        app.run(host=host, port=port, debug=debug, single_process=True)
