# -*- coding: utf-8 -*-
# @文件说明: Taskiq Broker 配置
"""
Broker 配置模块

定义三个 Broker 实例用于不同的队列:
- broker: 默认队列，用于普通任务（含定时任务）
- email_broker: 邮件队列，用于发送邮件等快速任务
- report_broker: 报表队列，用于生成报表等长时间任务

配置来源: backend/config/{env}_config.yaml
"""

import logging
from typing import Optional

from taskiq import SimpleRetryMiddleware, TaskiqEvents, TaskiqState
from taskiq_aio_pika import AioPikaBroker
from taskiq.result.result import TaskiqResult
from typing import TypeVar
from taskiq_redis import RedisAsyncResultBackend

from backend.apps.async_task.middlewares import LoggingMiddleware
from backend.apps.async_task.middlewares.persistence import TaskPersistenceMiddleware
from backend.config import Config

_R = TypeVar("_R")

# ================== 配置读取 ==================
# 从 Config 读取 Redis 和 RabbitMQ 配置
REDIS_URL: str = Config.redis.url
# RabbitMQ: dev_config 里是纯字符串，pro_config 里是包含 .url 的 dict，兼容两种
_rabbitmq_cfg = Config.rabbitmq
RABBITMQ_URL: str = _rabbitmq_cfg if isinstance(_rabbitmq_cfg, str) else _rabbitmq_cfg.url

# 结果过期时间 (秒)
RESULT_EXPIRE_TIME: int = 1800
if hasattr(Config, 'async_task') and hasattr(Config.async_task, 'result_expire_time'):
    RESULT_EXPIRE_TIME = Config.async_task.result_expire_time


# ================== Result Backend ==================
class SelectiveRedisResultBackend(RedisAsyncResultBackend[_R]):
    """支持按任务 label 跳过结果存储的 ResultBackend"""

    async def set_result(self, task_id: str, result: TaskiqResult[_R]) -> None:
        if not result.labels.get("save_result", True):
            return
        await super().set_result(task_id, result)


class _LazyResultBackend:
    """延迟初始化 ResultBackend，避免模块导入时（如 Alembic 迁移）依赖 Redis URL。

    Alembic 迁移 env.py 只需导入 ORM 模型（如 TaskRecord），不需要实际连接 Redis。
    但 broker.py 被 __init__.py 在模块级导入，若在模块级立即创建
    SelectiveRedisResultBackend（会解析 Redis URL），会导致缺少 REDIS_URL 的
    容器（如 migrate）在 import 阶段就崩溃。此代理类把真正的 ResultBackend 创建
    推迟到首次实际使用时（set_result/get_result），模块导入阶段不触碰 Redis URL。
    """

    def __init__(self):
        self._backend: "SelectiveRedisResultBackend | None" = None

    def _get_backend(self) -> SelectiveRedisResultBackend:
        if self._backend is None:
            if not REDIS_URL:
                raise ValueError(
                    f"Redis URL 未配置，无法初始化 ResultBackend。"
                    f"当前 REDIS_URL={REDIS_URL!r}。"
                    f"请设置环境变量 REDIS_URL（或 .env 中的对应变量）。"
                )
            self._backend = SelectiveRedisResultBackend(
                redis_url=REDIS_URL,
                result_ex_time=RESULT_EXPIRE_TIME,
                keep_results=True,
                prefix_str="taskiq:results",
                retry_on_timeout=True,
                socket_timeout=10,
                socket_connect_timeout=5,
                health_check_interval=30,
                socket_keepalive=True,
            )
        return self._backend

    def __getattr__(self, name: str):
        return getattr(self._get_backend(), name)


# 所有 Broker 共享同一个 Result Backend（延迟初始化）
result_backend = _LazyResultBackend()


def _create_broker(
    queue_name: str,
    qos: int = 10,
    max_async_tasks: Optional[int] = None,
) -> AioPikaBroker:
    """
    创建 Broker 实例的工厂函数

    Args:
        queue_name: RabbitMQ 队列名称
        qos: QoS 预取数量 (prefetch_count)
        max_async_tasks: 默认最大并发任务数 (用于文档说明，实际通过 CLI 控制)

    Returns:
        配置好的 AioPikaBroker 实例
    """
    from taskiq_aio_pika.exchange import Exchange
    from taskiq_aio_pika.queue import Queue

    broker = AioPikaBroker(
        url=RABBITMQ_URL,
        task_queues=[
            Queue(
                name=queue_name,
                durable=True,
                auto_delete=False,
            )
        ],
        qos=qos,
        exchange=Exchange(
            name="taskiq",
            declare=True,
            durable=True,
        ),
        # —— 启动竞态容错 ——
        # fail_fast=False: 首次连接失败时不立即抛错，改为按 reconnect_interval 重试，
        # 避免 worker 早于 RabbitMQ 就绪时崩溃循环（connect_robust 默认 fail_fast=True，
        # 首连失败直接 raise → worker 退出 → 进程管理器秒级重启 → 死循环）。
        fail_fast=False,
        reconnect_interval=2,   # 重连间隔 2 秒
    ).with_result_backend(result_backend)

    # 添加中间件
    broker = broker.with_middlewares(
        SimpleRetryMiddleware(default_retry_count=3),
        LoggingMiddleware(),
        TaskPersistenceMiddleware(),
    )

    return broker


# ================== Broker 实例 ==================

# 默认 Broker - 用于普通任务（含定时任务）
broker = _create_broker(
    queue_name="default",
    qos=10,
)

# 邮件 Broker - 用于快速、高并发任务
email_broker = _create_broker(
    queue_name="email",
    qos=5,
)

# 报表 Broker - 用于长时间运行任务
report_broker = _create_broker(
    queue_name="report",
    qos=1,  # 低 QoS，避免堆积
)


# ================== Worker 生命周期事件 ==================

async def _init_logging(state: TaskiqState) -> None:
    """初始化结构化日志 (Worker 进程中 taskiq CLI 不走 Sanic 入口，需手动调用)"""
    from backend.config.logging import setup_logging
    setup_logging()


async def _create_redis_pool(state: TaskiqState) -> None:
    """创建 Redis 连接池 (供 Worker 使用)"""
    from redis.asyncio import ConnectionPool

    # decode_responses=True: 与服务端共享池 (core/cache/redis_pool.py) 保持一致，
    # 任务里普遍按 str 处理 key/value，避免 bytes 转换。
    state.redis_pool = ConnectionPool.from_url(
        REDIS_URL,
        decode_responses=True,
        socket_timeout=10,
        socket_connect_timeout=5,
        retry_on_timeout=True,
        health_check_interval=30,
    )
    logging.info("Redis connection pool created for async_task worker")


async def _close_redis_pool(state: TaskiqState) -> None:
    """关闭 Redis 连接池"""
    if hasattr(state, "redis_pool"):
        await state.redis_pool.disconnect()
        logging.info("Redis connection pool closed for async_task worker")


# 为所有 Broker 注册生命周期事件
for _broker in [broker, email_broker, report_broker]:
    _broker.on_event(TaskiqEvents.WORKER_STARTUP)(_init_logging)
    _broker.on_event(TaskiqEvents.WORKER_STARTUP)(_create_redis_pool)
    _broker.on_event(TaskiqEvents.WORKER_SHUTDOWN)(_close_redis_pool)

# scheduler 进程走 CLIENT_STARTUP（非 WORKER_STARTUP），需要单独注册
broker.on_event(TaskiqEvents.CLIENT_STARTUP)(_init_logging)


# ================== 便捷导出 ==================

__all__ = [
    "broker",
    "email_broker",
    "report_broker",
    "result_backend",
    "REDIS_URL",
    "RABBITMQ_URL",
    "RESULT_EXPIRE_TIME",
]
