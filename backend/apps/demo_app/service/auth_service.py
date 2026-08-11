# -*- coding: utf-8 -*-
# @文件说明: demo_app 认证服务层

"""
示例认证服务（邮箱 + 密码）:
- register: 注册新用户 (默认 role=user)
- authenticate: 邮箱+密码登录
- refresh_access_token: 轮转 refresh token
- logout / logout_all: 撤销 refresh token

照此结构新增业务 service。
"""

import logging
from typing import Optional
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from backend.apps.common.auth.password import hash_password, verify_password
from backend.apps.common.auth.token import (
    create_access_token,
    generate_refresh_token,
    get_refresh_token_expiry,
    hash_refresh_token,
)
from backend.apps.common.utils.time import now_beijing
from backend.apps.demo_app.models.user import User, RefreshToken

logger = logging.getLogger(__name__)


class AuthenticationError(Exception):
    """认证错误"""
    pass


class DuplicateError(Exception):
    """重复注册"""
    pass


# ================== 注册 ==================

async def register(
    session: AsyncSession,
    email: str,
    password: str,
    nickname: str,
) -> User:
    """注册新用户。邮箱已注册时抛 DuplicateError。"""
    stmt = select(User).where(User.email == email)
    result = await session.execute(stmt)
    if result.scalar_one_or_none() is not None:
        raise DuplicateError("该邮箱已注册")

    user = User(
        email=email,
        password_hash=hash_password(password),
        nickname=nickname,
        roles=["user"],
    )
    session.add(user)
    await session.flush()
    return user


# ================== 登录 ==================

async def authenticate(
    session: AsyncSession,
    email: str,
    password: str,
    ip_address: Optional[str] = None,
    device_info: Optional[str] = None,
) -> tuple[User, str, str]:
    """邮箱+密码登录。返回 (User, access_token, refresh_token)。"""
    stmt = select(User).where(User.email == email)
    result = await session.execute(stmt)
    user = result.scalar_one_or_none()

    if user is None or not verify_password(password, user.password_hash):
        raise AuthenticationError("邮箱或密码不正确")

    if user.status != "active":
        raise AuthenticationError(f"账户状态异常: {user.status}")

    access_token = create_access_token(user_id=str(user.id), roles=user.roles)

    raw_refresh, token_hash = generate_refresh_token()
    refresh = RefreshToken(
        user_id=user.id,
        token_hash=token_hash,
        device_info=device_info,
        ip_address=ip_address,
        expires_at=get_refresh_token_expiry(),
    )
    session.add(refresh)

    user.last_login_at = now_beijing()
    user.last_login_ip = ip_address
    user.login_count = (user.login_count or 0) + 1

    await session.flush()
    return user, access_token, raw_refresh


# ================== Token 刷新 ==================

async def refresh_access_token(
    session: AsyncSession,
    raw_refresh_token: str,
    ip_address: Optional[str] = None,
) -> tuple[str, str]:
    """轮转 refresh token，返回 (new_access, new_refresh)。"""
    token_hash = hash_refresh_token(raw_refresh_token)

    stmt = select(RefreshToken).where(
        RefreshToken.token_hash == token_hash,
        RefreshToken.revoked_at.is_(None),
    )
    result = await session.execute(stmt)
    refresh = result.scalar_one_or_none()

    if refresh is None:
        raise AuthenticationError("无效的 refresh token")
    if refresh.expires_at < now_beijing():
        raise AuthenticationError("refresh token 已过期")

    # 撤销旧 token
    refresh.revoked_at = now_beijing()

    stmt = select(User).where(User.id == refresh.user_id)
    result = await session.execute(stmt)
    user = result.scalar_one_or_none()
    if user is None or user.status != "active":
        raise AuthenticationError("用户不存在或已禁用")

    new_access = create_access_token(user_id=str(user.id), roles=user.roles)
    new_raw, new_hash = generate_refresh_token()
    new_refresh = RefreshToken(
        user_id=user.id,
        token_hash=new_hash,
        ip_address=ip_address,
        expires_at=get_refresh_token_expiry(),
    )
    session.add(new_refresh)

    await session.flush()
    return new_access, new_raw


# ================== 登出 ==================

async def logout(session: AsyncSession, raw_refresh_token: str) -> bool:
    """撤销单个 refresh token，返回是否命中。"""
    token_hash = hash_refresh_token(raw_refresh_token)
    stmt = (
        update(RefreshToken)
        .where(
            RefreshToken.token_hash == token_hash,
            RefreshToken.revoked_at.is_(None),
        )
        .values(revoked_at=now_beijing())
    )
    result = await session.execute(stmt)
    await session.flush()
    return result.rowcount > 0
