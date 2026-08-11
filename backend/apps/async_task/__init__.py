# -*- coding: utf-8 -*-
# @文件说明: 异步任务模块 - 基于 Taskiq 实现
"""
异步任务模块

基于 Taskiq + RabbitMQ + Redis 构建的生产级异步任务系统。

特性:
- 多队列支持 (default / email / report)
- 分布式并发控制 (Redis)
- 任务结果存储 (Redis)
- 定时任务调度
- 进度追踪工具类 (TaskContext)

使用示例::

    from backend.apps.async_task import broker
    from backend.apps.async_task.tasks.email import send_email
    from backend.apps.async_task.decorators import TaskContext

    # 发送异步任务
    task = await send_email.kiq("user@example.com", "Subject", "Body")

启动 Worker::

    taskiq worker backend.apps.async_task:broker backend.apps.async_task.tasks.email
"""

# Step 1: 先导入所有 Broker (不能延迟，否则任务无法注册)
from backend.apps.async_task.broker import (
    broker,
    email_broker,
    report_broker,
    result_backend,
)

# Step 2: 导入任务模块 (必须在 Broker 之后)
# 这样任务装饰器才能正确注册到对应的 Broker
from backend.apps.async_task.tasks import email, report, scheduled  # noqa: F401

# Step 3: 导出工具类
from backend.apps.async_task.decorators import TaskContext  # noqa: F401

__all__ = [
    "broker",
    "email_broker",
    "report_broker",
    "result_backend",
    # 工具类
    "TaskContext",
]
