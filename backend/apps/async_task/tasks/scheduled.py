# -*- coding: utf-8 -*-
# @文件说明: 定时任务
"""
定时任务模块

定义周期性执行的定时任务，使用 schedule 参数配置执行计划。

启动调度器::

    taskiq scheduler backend.apps.async_task.scheduler:scheduler \\
        backend.apps.async_task.tasks.scheduled

支持的调度方式:
- cron: Cron 表达式 (如 "0 2 * * *" 每天凌晨2点)
- interval: 间隔时间 (如 timedelta(minutes=5))
- time: 指定时间点 (如 datetime(2026, 4, 1, 10, 0))

注意事项:
- 定时任务应该幂等 (多次执行结果相同)
- 避免长时间运行的定时任务
- 使用分布式锁防止重复执行 (可选)

新增定时任务模块后，必须在 start_scheduler.sh 的 SCHEDULER_TASKS 与
start_worker.sh 的 BROKER_TASKS[broker] 中追加 import 路径，否则任务
不会注册、定时器静默失效。
"""

import logging
from backend.apps.common.utils.time import now_beijing

from backend.apps.async_task import broker
from backend.apps.async_task.dependencies.redis import get_redis_connection
from redis.asyncio import Redis
from taskiq import TaskiqDepends

logger = logging.getLogger(__name__)


# ================== 周期性任务 ==================

@broker.task(
    task_name="scheduled:health_check",
    save_result=False,
    schedule=[{"cron": "*/30 * * * *"}],  # 每 30 分钟
)
async def health_check(
    redis: Redis = TaskiqDepends(get_redis_connection),
) -> dict:
    """
    健康检查任务

    定期检查系统各组件的健康状态（Redis / RabbitMQ / 数据库）。
    Redis 连接复用 worker 共享池 (Taskiq DI)，避免每次 from_url 新建连接。
    """
    checks = {
        "redis": False,
        "rabbitmq": False,
        "database": False,
    }

    try:
        # 检查 Redis (复用共享池连接，ping 失败仍记为 redis=False 而非任务失败)
        await redis.ping()
        checks["redis"] = True
    except Exception as e:
        logger.warning(f"Redis health check failed: {e}")

    try:
        # 检查 RabbitMQ
        import aio_pika
        from backend.apps.async_task.broker import RABBITMQ_URL
        connection = await aio_pika.connect_robust(RABBITMQ_URL)
        await connection.close()
        checks["rabbitmq"] = True
    except ImportError:
        logger.warning("aio_pika not installed, skipping RabbitMQ health check")
    except Exception as e:
        logger.warning(f"RabbitMQ health check failed: {e}")

    try:
        # 检查数据库
        from sqlalchemy import text
        from backend.core.database import get_session_factory
        session_factory = get_session_factory()
        async with session_factory() as session:
            await session.execute(text("SELECT 1"))
        checks["database"] = True
    except Exception as e:
        logger.warning(f"Database health check failed: {e}")

    all_healthy = all(checks.values())
    if not all_healthy:
        failed = [k for k, v in checks.items() if not v]
        error_detail = "; ".join(f"{k}: failed" for k in failed)
        logger.warning(f"Health check failed: {checks}")

        try:
            from backend.core.database import get_session_factory
            from backend.apps.async_task.models.task_record import TaskRecord
            session_factory = get_session_factory()
            async with session_factory() as session:
                record = TaskRecord(
                    task_id=f"health_check_{now_beijing().strftime('%Y%m%d%H%M%S')}",
                    task_name="scheduled:health_check",
                    broker_name="default",
                    status="failed",
                    error_type="HealthCheckFailed",
                    error_message=error_detail,
                    result=checks,
                    started_at=now_beijing(),
                    completed_at=now_beijing(),
                )
                session.add(record)
                await session.commit()
        except Exception as e:
            logger.error(f"Failed to save health check record: {e}")

    return {
        "healthy": all_healthy,
        "checks": checks,
        "timestamp": now_beijing().isoformat(),
    }


__all__ = [
    "health_check",
]
