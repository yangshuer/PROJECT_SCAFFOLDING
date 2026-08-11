# -*- coding: utf-8 -*-
# @文件说明: 任务执行记录模型

"""
TaskRecord — 异步任务执行记录持久化

记录每个任务从创建到完成/失败的全生命周期，
提供任务历史查询、问题排查和审计追踪能力。
"""

import uuid
from datetime import datetime
from backend.apps.common.utils.time import now_beijing

from sqlalchemy import Column, String, Text, Float, Integer, DateTime, Index

from backend.core.db_base import Base
from backend.core.db_types import _UUIDType, _JSONBType


class TaskRecord(Base):
    """任务执行记录"""

    __tablename__ = "task_records"

    id = Column(_UUIDType(), primary_key=True, default=uuid.uuid4)
    task_id = Column(String(64), unique=True, nullable=False, comment="Taskiq 分配的任务 ID")
    task_name = Column(String(200), nullable=False, comment="任务名称，如 email:send")
    broker_name = Column(String(50), nullable=False, comment="队列名: default/email/report")
    status = Column(String(20), nullable=False, default="pending", comment="pending/running/completed/failed")
    args = Column(_JSONBType(), nullable=True, comment="任务位置参数")
    kwargs = Column(_JSONBType(), nullable=True, comment="任务关键字参数")
    labels = Column(_JSONBType(), nullable=True, comment="标签，含 request_id 等")
    result = Column(_JSONBType(), nullable=True, comment="任务成功时的返回值")
    error_type = Column(String(100), nullable=True, comment="异常类名")
    error_message = Column(Text, nullable=True, comment="异常信息")
    traceback = Column(Text, nullable=True, comment="完整堆栈")
    execution_time = Column(Float, nullable=True, comment="执行耗时（秒）")
    retry_count = Column(Integer, nullable=False, default=0, comment="重试次数")
    started_at = Column(DateTime(timezone=True), nullable=True, comment="任务开始执行时间")
    completed_at = Column(DateTime(timezone=True), nullable=True, comment="任务完成/失败时间")
    created_at = Column(DateTime(timezone=True), nullable=False, default=now_beijing, comment="记录创建时间")
    updated_at = Column(DateTime(timezone=True), nullable=False, default=now_beijing, onupdate=now_beijing, comment="记录更新时间")

    __table_args__ = (
        Index("idx_task_records_task_name", "task_name"),
        Index("idx_task_records_status", "status"),
        Index("idx_task_records_broker_name", "broker_name"),
        Index("idx_task_records_created_at", "created_at"),
        Index("idx_task_records_task_name_created", "task_name", "created_at"),
    )
