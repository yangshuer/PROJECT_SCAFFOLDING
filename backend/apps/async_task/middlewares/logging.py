# -*- coding: utf-8 -*-
# @时间: 2026-03-26
# @开发者: yangshuer
# @文件说明: 日志中间件
"""
日志中间件

记录任务执行的完整生命周期日志，包括:
- 任务开始
- 任务完成
- 任务失败

使用方式:
    from backend.apps.async_task import broker
    from backend.apps.async_task.middlewares import LoggingMiddleware

    broker = broker.with_middlewares(LoggingMiddleware())
"""

import logging
import time
from typing import Any, Optional

import structlog.contextvars
from taskiq.abc.middleware import TaskiqMiddleware
from taskiq.message import TaskiqMessage
from taskiq.result import TaskiqResult

logger = logging.getLogger("async_task")


class LoggingMiddleware(TaskiqMiddleware):
    """
    任务日志中间件

    记录任务执行的关键事件，便于:
    - 问题排查
    - 性能监控
    - 审计追踪
    """

    def __init__(
        self,
        log_args: bool = True,
        log_result: bool = False,
        log_error_traceback: bool = True,
        max_arg_length: int = 200,
        max_result_length: int = 500,
    ):
        """
        初始化日志中间件

        Args:
            log_args: 是否记录任务参数
            log_result: 是否记录任务结果
            log_error_traceback: 是否记录错误堆栈
            max_arg_length: 参数日志最大长度
            max_result_length: 结果日志最大长度
        """
        self.log_args = log_args
        self.log_result = log_result
        self.log_error_traceback = log_error_traceback
        self.max_arg_length = max_arg_length
        self.max_result_length = max_result_length
        # 成功时不记录日志的任务前缀（只记录失败，失败仍由 on_error 打 ERROR）
        # scheduled:health_check 每 30 分钟跑一次，start/complete 刷屏。
        self.quiet_tasks = ("scheduled:health_check",)

    def _truncate(self, value: str, max_length: int) -> str:
        """截断字符串"""
        if len(value) > max_length:
            return value[:max_length] + "..."
        return value

    def _format_args(self, message: TaskiqMessage) -> str:
        """格式化任务参数"""
        if not self.log_args:
            return ""

        parts = []
        if message.args:
            args_str = str(message.args)
            parts.append(f"args={self._truncate(args_str, self.max_arg_length)}")
        if message.kwargs:
            kwargs_str = str(message.kwargs)
            parts.append(f"kwargs={self._truncate(kwargs_str, self.max_arg_length)}")

        return " ".join(parts)

    def _is_quiet(self, task_name: str) -> bool:
        return task_name.startswith(self.quiet_tasks)

    async def pre_execute(self, message: TaskiqMessage) -> TaskiqMessage:
        """
        任务执行前的钩子

        Args:
            message: 任务消息

        Returns:
            修改后的消息 (此处不修改)
        """
        # 从 labels 恢复 request_id 到 structlog context vars
        rid = message.labels.get("request_id", "") if message.labels else ""
        if rid:
            structlog.contextvars.bind_contextvars(request_id=rid)

        if not self._is_quiet(message.task_name):
            args_str = self._format_args(message)
            logger.info(
                f"Task started: {message.task_name}",
                extra={
                    "task_id": message.task_id,
                    "task_name": message.task_name,
                    "labels": dict(message.labels),
                    "task_args": str(message.args)[:self.max_arg_length] if self.log_args else None,
                    "task_kwargs": str(message.kwargs)[:self.max_arg_length] if self.log_args else None,
                },
            )
        return message

    async def post_execute(
        self,
        message: TaskiqMessage,
        result: TaskiqResult[Any],
    ) -> None:
        """
        任务执行后的钩子

        Args:
            message: 任务消息
            result: 执行结果
        """
        if result.is_err:
            return  # 错误情况由 on_error 处理

        if self._is_quiet(message.task_name):
            return

        result_str = ""
        if self.log_result and result.return_value is not None:
            result_str = self._truncate(str(result.return_value), self.max_result_length)

        logger.info(
            f"Task completed: {message.task_name}",
            extra={
                "task_id": message.task_id,
                "task_name": message.task_name,
                "execution_time": f"{result.execution_time:.3f}s",
                "result": result_str if self.log_result else None,
            },
        )

    async def post_save(
        self,
        message: TaskiqMessage,
        result: TaskiqResult[Any],
    ) -> None:
        """结果保存后的钩子（由 taskiq 框架自动调用）。"""

    async def on_error(
        self,
        message: TaskiqMessage,
        result: TaskiqResult[Any],
        exception: BaseException,
    ) -> None:
        """
        任务执行出错的钩子

        Args:
            message: 任务消息
            result: 执行结果
            exception: 异常对象
        """
        log_method = logger.error
        log_msg = f"Task failed: {message.task_name} - {type(exception).__name__}: {exception}"

        extra = {
            "task_id": message.task_id,
            "task_name": message.task_name,
            "error_type": type(exception).__name__,
            "error_message": str(exception),
            "execution_time": f"{result.execution_time:.3f}s" if result else None,
            "labels": dict(message.labels) if message.labels else {},
        }

        if self.log_error_traceback:
            import traceback
            extra["traceback"] = traceback.format_exc()

        log_method(log_msg, extra=extra, exc_info=self.log_error_traceback)


__all__ = ["LoggingMiddleware"]
