# -*- coding: utf-8 -*-
# @时间: 2026-04-15
# @文件说明: 任务持久化中间件

"""
TaskPersistenceMiddleware — 将任务执行记录写入 PostgreSQL

在任务生命周期各阶段自动记录:
- pre_execute:  INSERT 记录 (status=running)；重试轮次同 task_id 再入时重置既有记录
- post_execute: UPDATE 记录 (status=completed)
- on_error:     UPDATE 记录 (status=failed)
- startup:      worker 崩溃对账——清扫上一进程遗留的超时 running 记录标记为 failed

DB 写入失败不影响任务执行（静默降级）。
"""

import json
import logging
import traceback
from datetime import timedelta
from backend.apps.common.utils.time import now_beijing
from typing import Any, Optional

from sqlalchemy.exc import IntegrityError
from taskiq.abc.middleware import TaskiqMiddleware
from taskiq.message import TaskiqMessage
from taskiq.result import TaskiqResult

logger = logging.getLogger("async_task")

# worker 崩溃对账：running 记录超过该分钟数无任何更新即视为上一进程遗留。
# 注意：实际执行时长超过该值的常驻任务会被误标（其 worker 存活但无 DB 写入），
# 有此类长任务时请在 yaml 调大 async_task.persistence.stale_running_minutes。
DEFAULT_STALE_RUNNING_MINUTES = 30


class TaskPersistenceMiddleware(TaskiqMiddleware):
    """任务执行记录持久化中间件"""

    def __init__(
        self,
        max_arg_length: int = 2000,
        max_result_length: int = 2000,
        stale_running_minutes: Optional[int] = None,
    ):
        self.max_arg_length = max_arg_length
        self.max_result_length = max_result_length
        # task_id -> record_id 映射 (内存级，worker 进程内有效)
        self._record_ids: dict[str, str] = {}
        self._stale_running_minutes = stale_running_minutes

    def _stale_minutes(self) -> int:
        """对账阈值：构造参数 > yaml 配置 > 默认值"""
        if self._stale_running_minutes is not None:
            return self._stale_running_minutes
        try:
            from backend.config import Config

            cfg = getattr(Config, "async_task", {}).get("persistence", {})
            return int(cfg.get("stale_running_minutes", DEFAULT_STALE_RUNNING_MINUTES))
        except Exception:
            return DEFAULT_STALE_RUNNING_MINUTES

    @staticmethod
    def _truncate(value: str, max_length: int) -> str:
        if len(value) > max_length:
            return value[:max_length] + "..."
        return value

    def _serialize_args(self, args) -> Any:
        """序列化并截断任务参数"""
        try:
            raw = json.dumps(args, ensure_ascii=False, default=str)
            return json.loads(self._truncate(raw, self.max_arg_length))
        except Exception:
            return str(args)[:self.max_arg_length]

    def _get_broker_name(self) -> str:
        """从 broker 实例提取队列名"""
        try:
            queues = self.broker._task_queues
            if queues:
                return queues[0].name
        except Exception:
            pass
        return "unknown"

    async def pre_execute(self, message: TaskiqMessage) -> TaskiqMessage:
        try:
            from backend.core.database import get_session_factory
            from backend.apps.async_task.models.task_record import TaskRecord

            record = TaskRecord(
                task_id=message.task_id,
                task_name=message.task_name,
                broker_name=self._get_broker_name(),
                status="running",
                args=self._serialize_args(message.args) if message.args else None,
                kwargs=self._serialize_args(message.kwargs) if message.kwargs else None,
                labels=dict(message.labels) if message.labels else None,
                started_at=now_beijing(),
            )

            session_factory = get_session_factory()
            async with session_factory() as session:
                session.add(record)
                try:
                    await session.commit()
                except IntegrityError:
                    # 重试轮次：SimpleRetryMiddleware 以同一 task_id 重投，pre_execute
                    # 再次触发——重置既有记录为 running，而非二次 INSERT 撞唯一约束
                    await session.rollback()
                    from sqlalchemy import select

                    stmt = select(TaskRecord).where(TaskRecord.task_id == message.task_id)
                    existing = (await session.execute(stmt)).scalar_one_or_none()
                    if existing is None:
                        raise
                    existing.status = "running"
                    existing.started_at = now_beijing()
                    existing.completed_at = None
                    existing.error_type = None
                    existing.error_message = None
                    existing.traceback = None
                    existing.retry_count = (existing.retry_count or 0) + 1
                    await session.commit()
                    self._record_ids[message.task_id] = str(existing.id)
                else:
                    self._record_ids[message.task_id] = str(record.id)
        except Exception:
            logger.exception("Failed to persist task record on pre_execute")

        return message

    async def startup(self) -> None:
        """worker 启动对账：上一进程崩溃时 running 记录会永久悬挂（内存映射随进程丢失，
        post_execute/on_error 再也不会回来更新它们）。此处按 updated_at 超时判定清扫。

        多 worker/多队列进程各跑一次 startup，UPDATE 幂等（第二次清扫窗口内已无残留）。
        """
        try:
            from sqlalchemy import update

            from backend.core.database import get_session_factory
            from backend.apps.async_task.models.task_record import TaskRecord

            cutoff = now_beijing() - timedelta(minutes=self._stale_minutes())
            session_factory = get_session_factory()
            async with session_factory() as session:
                result = await session.execute(
                    update(TaskRecord)
                    .where(TaskRecord.status == "running", TaskRecord.updated_at < cutoff)
                    .values(
                        status="failed",
                        error_type="WorkerCrash",
                        error_message=(
                            f"worker 崩溃对账：running 超过 {self._stale_minutes()} 分钟无更新，"
                            "启动期标记为 failed"
                        ),
                        completed_at=now_beijing(),
                        updated_at=now_beijing(),
                    )
                )
                await session.commit()
                if result.rowcount:
                    logger.warning(
                        f"启动对账：{result.rowcount} 条遗留 running 记录已标记 failed"
                    )
        except Exception:
            logger.exception("Task record reconciliation on startup failed")

    async def post_execute(
        self,
        message: TaskiqMessage,
        result: TaskiqResult[Any],
    ) -> None:
        if result.is_err:
            return  # 由 on_error 处理

        await self._update_record(
            message.task_id,
            status="completed",
            result=self._serialize_args(result.return_value) if result.return_value is not None else None,
            execution_time=result.execution_time,
        )

    async def on_error(
        self,
        message: TaskiqMessage,
        result: TaskiqResult[Any],
        exception: BaseException,
    ) -> None:
        tb_str = None
        try:
            tb_str = traceback.format_exception(type(exception), exception, exception.__traceback__)
            tb_str = "".join(tb_str)
        except Exception:
            pass

        await self._update_record(
            message.task_id,
            status="failed",
            error_type=type(exception).__name__,
            error_message=self._truncate(str(exception), 2000),
            traceback=tb_str,
            execution_time=result.execution_time if result else None,
        )

    async def _update_record(
        self,
        task_id: str,
        *,
        status: str,
        result: Any = None,
        error_type: str | None = None,
        error_message: str | None = None,
        traceback: str | None = None,
        execution_time: float | None = None,
    ) -> None:
        try:
            from backend.core.database import get_session_factory
            from backend.apps.async_task.models.task_record import TaskRecord
            from sqlalchemy import select

            record_id = self._record_ids.pop(task_id, None)
            if not record_id:
                return

            session_factory = get_session_factory()
            async with session_factory() as session:
                stmt = select(TaskRecord).where(TaskRecord.id == record_id)
                db_result = await session.execute(stmt)
                record = db_result.scalar_one_or_none()
                if record is None:
                    return

                record.status = status
                record.completed_at = now_beijing()
                record.updated_at = now_beijing()
                if result is not None:
                    record.result = result
                if error_type is not None:
                    record.error_type = error_type
                if error_message is not None:
                    record.error_message = error_message
                if traceback is not None:
                    record.traceback = traceback
                if execution_time is not None:
                    record.execution_time = execution_time

                await session.commit()
        except Exception:
            logger.exception("Failed to update task record on completion")
            # 清理映射，防止内存泄漏
            self._record_ids.pop(task_id, None)
