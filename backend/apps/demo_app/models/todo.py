# -*- coding: utf-8 -*-
# @文件说明: demo_app Todo 模型（单表 CRUD 示例）

import uuid
from backend.apps.common.utils.time import now_beijing

from sqlalchemy import Column, String, Boolean, ForeignKey, DateTime

from backend.apps.common.models.base import Base
from backend.core.db_types import _uuid_col


class Todo(Base):
    """待办事项表（演示单表 CRUD + 缓存 + 按用户隔离）"""
    __tablename__ = "todos"

    id = _uuid_col(primary_key=True, default=uuid.uuid4)
    user_id = _uuid_col(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False, comment="所属用户",
    )
    title = Column(String(200), nullable=False, comment="标题")
    done = Column(Boolean, nullable=False, default=False, comment="是否完成")
    created_at = Column(DateTime(timezone=True), nullable=False, default=now_beijing)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=now_beijing, onupdate=now_beijing)

    __table_args__ = ({"extend_existing": True},)
