# -*- coding: utf-8 -*-
# @文件说明: 任务定义模块

from backend.apps.async_task.tasks.email import send_email
from backend.apps.async_task.tasks.report import generate_report
from backend.apps.async_task.tasks.scheduled import health_check

__all__ = [
    "send_email",
    "generate_report",
    "health_check",
]
