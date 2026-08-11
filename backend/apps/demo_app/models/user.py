# -*- coding: utf-8 -*-
# @文件说明: demo_app 用户与 RefreshToken 模型（示例，照此结构新增业务表）

import uuid
from datetime import datetime
from backend.apps.common.utils.time import now_beijing

from sqlalchemy import Column, String, Integer, ForeignKey, DateTime
from sqlalchemy.orm import relationship

from backend.apps.common.models.base import Base
from backend.core.db_types import _uuid_col, _json_col


class User(Base):
    """用户表（示例：最小字段集，演示邮箱密码认证 + 角色）"""
    __tablename__ = "users"

    id = _uuid_col(primary_key=True, default=uuid.uuid4)
    email = Column(String(255), nullable=False, unique=True, comment="登录邮箱")
    password_hash = Column(String(255), nullable=False, comment="密码哈希 (bcrypt)")
    nickname = Column(String(100), nullable=False, comment="昵称")
    roles = _json_col(
        nullable=False, default=lambda: ["user"],
        comment="角色列表: [user] / [admin] / [user, admin]",
    )
    status = Column(
        String(20), nullable=False, default="active",
        comment="状态: active / suspended / deleted",
    )
    last_login_at = Column(DateTime(timezone=True), nullable=True, comment="最后登录时间")
    last_login_ip = Column(String(45), nullable=True, comment="最后登录 IP")
    login_count = Column(Integer, nullable=False, default=0, comment="登录次数")
    created_at = Column(DateTime(timezone=True), nullable=False, default=now_beijing)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=now_beijing, onupdate=now_beijing)

    refresh_tokens = relationship("RefreshToken", back_populates="user", cascade="all, delete-orphan")

    __table_args__ = ({"extend_existing": True},)


class RefreshToken(Base):
    """Refresh Token 表 — Token 轮转与撤销"""
    __tablename__ = "refresh_tokens"

    id = _uuid_col(primary_key=True, default=uuid.uuid4)
    user_id = _uuid_col(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False, comment="所属用户",
    )
    token_hash = Column(String(128), nullable=False, unique=True, comment="SHA-256 hash")
    device_info = Column(String(255), nullable=True, comment="User-Agent / 设备标识")
    ip_address = Column(String(45), nullable=True, comment="创建时 IP")
    expires_at = Column(DateTime(timezone=True), nullable=False, comment="过期时间")
    revoked_at = Column(DateTime(timezone=True), nullable=True, comment="撤销时间 (非 NULL 表示已撤销)")
    created_at = Column(DateTime(timezone=True), nullable=False, default=now_beijing)

    user = relationship("User", back_populates="refresh_tokens")

    __table_args__ = ({"extend_existing": True},)
