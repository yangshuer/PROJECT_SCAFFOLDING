# -*- coding: utf-8 -*-
# @时间: 2026-03-31
# @文件说明: 结构化日志配置
"""
集中式日志配置模块

基于 structlog 实现结构化日志输出:
- 开发环境: 彩色控制台输出
- 生产环境: JSON 格式输出

使用方式:
    from backend.config.logging import setup_logging
    setup_logging()

所有现有 logging.getLogger(__name__) 无需修改即可获得结构化输出。
"""

import errno
import logging
import logging.handlers
import os
import re
from datetime import datetime, timedelta, timezone

import structlog
from structlog.stdlib import ProcessorFormatter

from backend.config import Config

# 北京时间 UTC+8
BEIJING_TZ = timezone(timedelta(hours=8))

# 幂等保护标志
_CONFIGURED = False

# 默认需要静默的第三方 logger (设为 WARNING)
DEFAULT_QUIET_LOGGERS = [
    "taskiq",
    "taskiq.dependencies.ctx",
    "taskiq.worker",
    "taskiq.redis_schedule_source",
    "sqlalchemy.engine",
    "httpx",
    "httpcore",
    "asyncio",         # "Executing task took X seconds" 非常啰嗦
    "aio_pika",
    "aio_pika.robust_connection",
    "aio_pika.connection",
    "aiormq",
    "aiormq.connection",
    "urllib3",
    "urllib3.connectionpool",
    "sanic.access",
    "sanic.server.protocols.http_protocol",
]

# ANSI escape code pattern
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def _strip_ansi(_, __, event_dict):
    """Strip ANSI escape codes from log event messages."""
    for key in ("event", "level"):
        val = event_dict.get(key)
        if isinstance(val, str):
            event_dict[key] = _ANSI_RE.sub("", val)
    return event_dict


def _beijing_timestamper(_, __, event_dict):
    """使用北京时间 (UTC+8) 的时间戳，替代默认的 UTC 时间。"""
    now = datetime.now(BEIJING_TZ)
    event_dict["timestamp"] = now.isoformat()
    return event_dict


class _DropWSCloseEnotconn(logging.Filter):
    """过滤 Sanic websockets 关闭连接时的 OSError(ENOTCONN) 良性噪音。

    根因：sanic/server/websockets/impl.py 的 auto_close_connection() 只
    except RuntimeError，漏了 OSError；客户端先断开 TCP 时服务端半关闭
    socket.shutdown(SHUT_WR) 抛 OSError [Errno 107]，落到 except BaseException
    被记成完整 ERROR 堆栈。但 Sanic 的 finally 仍会用 transport.abort() 正常收尾，
    连接不受影响、无残留、可重连。这里仅丢弃这一条特定 ERROR，保留该 logger
    的其他真实错误。
    """

    def filter(self, record: logging.LogRecord) -> bool:
        if record.levelno != logging.ERROR:
            return True
        if "Error closing websocket connection" not in record.getMessage():
            return True
        exc = record.exc_info[1] if record.exc_info else None
        if isinstance(exc, OSError) and exc.errno == errno.ENOTCONN:
            return False  # 丢弃良性噪音
        return True


def setup_logging() -> None:
    """
    初始化 structlog + stdlib logging 集成。

    幂等: 多次调用安全（仅首次生效）。
    """
    global _CONFIGURED
    if _CONFIGURED:
        return

    # 读取配置
    log_cfg = Config.get("logging", {})
    level_name = log_cfg.get("level", "INFO")
    log_format = log_cfg.get("format", "console") if isinstance(log_cfg, dict) else "console"

    # 确保 log_format 是字符串 (兼容旧配置中 format 为 python 格式串的情况)
    if not isinstance(log_format, str) or log_format.startswith("%"):
        log_format = "console"

    # 环境判断: pro 环境默认 JSON
    env = os.getenv("SERVER_START_MODE", "dev").lower()
    if env == "pro" and log_format == "console":
        log_format = "json"

    level = getattr(logging, level_name.upper(), logging.INFO)

    # structlog 共享 pre-chain
    shared_processors = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        # 提取 stdlib logging 经 extra={...} 传入的额外字段（如 request_id/trace_id 等）
        # 并入 event_dict，否则这些字段在 ProcessorFormatter 渲染时会全部丢失。
        structlog.stdlib.ExtraAdder(),
        _beijing_timestamper,
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
        structlog.stdlib.PositionalArgumentsFormatter(),
        _strip_ansi,
    ]

    # 配置 structlog
    structlog.configure(
        processors=[
            *shared_processors,
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )

    # 选择渲染器
    if log_format == "json":
        renderer = structlog.processors.JSONRenderer(ensure_ascii=False)
    else:
        renderer = structlog.dev.ConsoleRenderer()

    # 配置 stdlib root logger
    formatter = ProcessorFormatter(
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            renderer,
        ],
        foreign_pre_chain=shared_processors,
    )

    handler = logging.StreamHandler()
    handler.setFormatter(formatter)

    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)

    # 同时输出到文件 (供 Promtail 采集)
    log_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "logs")
    os.makedirs(log_dir, exist_ok=True)
    file_handler = logging.handlers.RotatingFileHandler(
        os.path.join(log_dir, "app.log"),
        maxBytes=50 * 1024 * 1024,  # 50MB
        backupCount=5,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    root.addHandler(file_handler)

    # 静默第三方 logger
    custom_loggers = {}
    if isinstance(log_cfg, dict) and "loggers" in log_cfg:
        # 从 YAML 读取 per-logger 级别
        custom_loggers = log_cfg["loggers"]
        if not isinstance(custom_loggers, dict):
            custom_loggers = {}

    # 设置自定义 logger 级别 (YAML 中指定的，如 asyncio: ERROR)
    for logger_name, logger_level in custom_loggers.items():
        logging.getLogger(logger_name).setLevel(
            getattr(logging, str(logger_level).upper(), logging.WARNING)
        )

    # 设置默认静默 logger (YAML 中未指定的才用 WARNING 默认值)
    custom_names = set(custom_loggers.keys())
    for name in DEFAULT_QUIET_LOGGERS:
        if name not in custom_names:
            logging.getLogger(name).setLevel(logging.WARNING)

    # 过滤 Sanic websockets 关闭连接时的 OSError(ENOTCONN) 良性噪音
    # （客户端先断开时半关闭 TCP 失败；Sanic 只 except RuntimeError 漏了 OSError，
    # 但 finally 仍正常 abort 收尾，不影响连接）
    logging.getLogger("sanic.websockets").addFilter(_DropWSCloseEnotconn())

    # ================== 任务日志专用 handler ==================
    # 输出到 backend/logs/tasks.log，强制 JSON Lines 格式，供下游日志系统消费
    task_logger = logging.getLogger("async_task")
    task_json_formatter = ProcessorFormatter(
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            structlog.processors.JSONRenderer(ensure_ascii=False),
        ],
        foreign_pre_chain=shared_processors,
    )
    task_log_handler = logging.handlers.RotatingFileHandler(
        os.path.join(log_dir, "tasks.log"),
        maxBytes=100 * 1024 * 1024,  # 100MB
        backupCount=10,
        encoding="utf-8",
    )
    task_log_handler.setFormatter(task_json_formatter)
    task_logger.addHandler(task_log_handler)
    task_logger.setLevel(level)
    task_logger.propagate = False  # 不重复写入 app.log

    _CONFIGURED = True

    # 配置 Sanic 日志也走 structlog
    _configure_sanic_logging(formatter)

    # 使用 structlog 记录初始化完成（测试 structlog 是否工作）
    _logger = structlog.get_logger("config.logging")
    _logger.info(
        "Logging initialized",
        level=level_name,
        format=log_format,
        environment=env,
    )


def reset_logging() -> None:
    """重置日志配置（仅用于测试）"""
    global _CONFIGURED
    _CONFIGURED = False


def _configure_sanic_logging(formatter: ProcessorFormatter) -> None:
    """
    配置 Sanic 的 access/error logger 使用 structlog 格式化。

    确保 Sanic 的请求日志与业务日志保持一致的格式（JSON 或彩色控制台）。
    """
    for logger_name in ("sanic.access", "sanic.error", "sanic.root"):
        sanic_logger = logging.getLogger(logger_name)
        sanic_logger.handlers.clear()
        handler = logging.StreamHandler()
        handler.setFormatter(formatter)
        if logger_name == "sanic.access":
            handler.setLevel(logging.WARNING)
        sanic_logger.addHandler(handler)
        sanic_logger.setLevel(logging.WARNING if logger_name == "sanic.access" else logging.NOTSET)
        sanic_logger.propagate = False


def setup_request_tracing(app) -> None:
    """
    为 Sanic 应用注册 request_id 中间件。

    在请求入口提取/生成 request_id，绑定到 structlog context vars，
    使得整个请求链路中的日志自动携带 request_id。

    Args:
        app: Sanic 应用实例
    """
    import structlog.contextvars
    from backend.config.tracing import new_request_id

    @app.before_server_start
    async def _disable_access_log(app):
        # Sanic 在 debug=True 时自动开启 ACCESS_LOG，产生大量空 event 日志
        app.config.ACCESS_LOG = False
        # 静默 KeepAlive Timeout 等 DEBUG 消息（spawn 模式下子进程不继承主进程 logging 配置）
        logging.getLogger("sanic.server.protocols.http_protocol").setLevel(logging.WARNING)

    @app.middleware("request")
    async def _inject_request_id(request):
        rid = request.headers.get("X-Request-ID", "") or new_request_id()
        request.ctx.request_id = rid
        structlog.contextvars.bind_contextvars(request_id=rid)

    @app.middleware("response")
    async def _attach_request_id(request, response):
        rid = getattr(request.ctx, "request_id", "")
        if rid:
            response.headers["X-Request-ID"] = rid


