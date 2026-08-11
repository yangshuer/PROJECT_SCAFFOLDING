# -*- coding: utf-8 -*-
# @文件说明: demo_app 认证 schemas（请求/响应）

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, EmailStr, Field

from backend.apps.common.schemas.base import BeijingTimeModel


# ================== 请求 ==================

class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    nickname: str = Field(min_length=1, max_length=100)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class RefreshTokenRequest(BaseModel):
    refresh_token: str


class LogoutRequest(BaseModel):
    refresh_token: str


# ================== 响应 ==================

class UserInfoResponse(BaseModel):
    """用户信息（不包含密码哈希）"""
    id: str
    email: str
    nickname: str
    roles: list[str] = []
    status: str

    @classmethod
    def model_validate_user(cls, user) -> "UserInfoResponse":
        return cls(
            id=str(user.id),
            email=user.email,
            nickname=user.nickname,
            roles=list(user.roles or []),
            status=user.status,
        )


class RegisterResponse(BeijingTimeModel):
    id: str
    email: str
    nickname: str
    created_at: datetime


class LoginResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "Bearer"
    expires_in: int = 3600
    user: UserInfoResponse


class RefreshTokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "Bearer"
    expires_in: int = 3600


class MessageResponse(BaseModel):
    status: str
