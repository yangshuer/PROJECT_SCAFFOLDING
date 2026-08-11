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
