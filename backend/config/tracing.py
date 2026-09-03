# -*- coding: utf-8 -*-
# @时间: 2026-03-31
# @文件说明: 请求追踪
"""
请求追踪模块

提供 request_id 的生成和传播，贯穿:
- Sanic HTTP 请求
- Taskiq 异步任务
- Agent 执行链路

基于 contextvars 实现异步安全的上下文传播。
"""

import contextvars
from uuid import uuid4

# 当前请求 ID
request_id: contextvars.ContextVar[str] = contextvars.ContextVar(
    "request_id", default=""
)


def new_request_id() -> str:
    """生成新的 request_id 并设置到当前上下文"""
    rid = uuid4().hex[:16]
    request_id.set(rid)
    return rid


def get_request_id() -> str:
    """获取当前上下文的 request_id"""
    return request_id.get("")


def task_labels() -> dict[str, str]:
    """采集当前请求上下文的追踪标签，供任务投递时携带。

    worker 侧 TaskLoggingMiddleware.pre_execute 从 labels 恢复 request_id，
    实现 HTTP → 异步任务的链路贯穿。读 structlog contextvars（与
    setup_request_tracing 的绑定同一来源），无 request_id 时返回空 dict
    （定时任务等无 HTTP 上下文的投递点属正常情况）。

    用法::

        task = await my_task.kicker().with_labels(**task_labels()).kiq(...)
    """
    import structlog

    rid = structlog.contextvars.get_contextvars().get("request_id", "")
    return {"request_id": rid} if rid else {}
