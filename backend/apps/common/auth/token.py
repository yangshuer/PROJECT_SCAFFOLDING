# -*- coding: utf-8 -*-
# @时间: 2026-04-06
# @开发者: yangshuer
# @文件说明: JWT Token 与 Refresh Token 工具

"""
Token 管理:
- access_token: JWT, 短期 (1h), payload 含 sub/roles
- refresh_token: opaque (非 JWT), 长期 (30d), 数据库存 SHA-256 hash

使用方式:
    from backend.apps.common.auth.token import (
        create_access_token, generate_refresh_token,
        verify_refresh_token, revoke_refresh_token,
        require_role,
    )
"""

import hashlib
import secrets
import time
import logging
from datetime import datetime, timedelta
from backend.apps.common.utils.time import now_beijing
from functools import wraps
from typing import Optional

from sanic import Request
from sanic.response import json

from backend.config import Config as AppConfig

logger = logging.getLogger(__name__)

# 绝不允许用于签名的值：env 未设置时 ${DEV_JWT_SECRET} 展开为空串，
# 占位符则是历史回退值——两者都意味着调用方根本没配密钥
_FORBIDDEN_SECRETS = {"", "change-me-in-production"}


def _get_jwt_config() -> tuple[str, str]:
    """读取 security.jwt 的 secret/algorithm，配置缺失时立即失败。

    宁可启动期报错，绝不静默用空/占位密钥签名——那等于任何人都能伪造 token。
    """
    jwt_config = getattr(AppConfig, "security", {}).get("jwt", {})
    if hasattr(jwt_config, "secret"):
        secret = jwt_config.secret
        algorithm = jwt_config.algorithm if hasattr(jwt_config, "algorithm") else "HS256"
    else:
        secret = jwt_config.get("secret", "")
        algorithm = jwt_config.get("algorithm", "HS256")

    if secret in _FORBIDDEN_SECRETS:
        raise RuntimeError(
            "security.jwt.secret 未配置或为占位值，拒绝签发/校验 token；"
            "请在 backend/.env 或 config/.env.dev 设置 DEV_JWT_SECRET（生产为 PRO_JWT_SECRET）"
        )
    return secret, algorithm


# ================== Access Token (JWT) ==================

def create_access_token(
    user_id: str,
    roles: list[str],
    permissions: Optional[list[str]] = None,
    expire_seconds: Optional[int] = None,
) -> str:
    """
    生成 JWT access token

    Args:
        user_id: 用户 UUID
        roles: 用户角色列表, 如 ["user"] 或 ["user", "expert"]
        permissions: 权限列表
        expire_seconds: 过期时间 (秒), 默认从配置读取

    Returns:
        JWT token 字符串
    """
    import jwt

    secret, algorithm = _get_jwt_config()

    if expire_seconds is None:
        apps_cfg = getattr(AppConfig, "apps", {})
        if hasattr(apps_cfg, "get"):
            expire_seconds = apps_cfg.get("jwt", {}).get("access_token_expire_seconds", 3600)
        else:
            expire_seconds = 3600

    payload = {
        "sub": str(user_id),
        "roles": roles,
        "type": "access",
        "iat": int(time.time()),
        "exp": int(time.time()) + expire_seconds,
        "permissions": permissions or [],
    }

    return jwt.encode(payload, secret, algorithm=algorithm)


def decode_access_token(token: str) -> Optional[dict]:
    """
    解码 JWT access token

    Returns:
        payload dict, 或 None (无效/过期)
    """
    import jwt

    secret, algorithm = _get_jwt_config()

    try:
        payload = jwt.decode(token, secret, algorithms=[algorithm], leeway=30)
        return payload
    except jwt.ExpiredSignatureError:
        logger.debug("JWT token expired")
        return None
    except jwt.InvalidTokenError as e:
        logger.debug(f"Invalid JWT token: {e}")
        return None


# ================== Refresh Token (Opaque) ==================

def generate_refresh_token() -> tuple[str, str]:
    """
    生成 opaque refresh token

    Returns:
        (raw_token, sha256_hash) — raw_token 返回给客户端, hash 存数据库
    """
    raw = secrets.token_hex(32)  # 64 字符
    token_hash = hashlib.sha256(raw.encode()).hexdigest()
    return raw, token_hash


def hash_refresh_token(raw_token: str) -> str:
    """将原始 refresh token 转为 SHA-256 hash"""
    return hashlib.sha256(raw_token.encode()).hexdigest()


def get_refresh_token_expiry() -> datetime:
    """获取 refresh token 过期时间"""
    apps_cfg = getattr(AppConfig, "apps", {})
    if hasattr(apps_cfg, "get"):
        days = apps_cfg.get("jwt", {}).get("refresh_token_expire_days", 30)
    else:
        days = 30
    return now_beijing() + timedelta(days=days)


# ================== 角色校验装饰器 ==================

def require_role(*required_roles: str):
    """
    角色校验装饰器 — 检查用户的 roles 列表是否包含所需角色 (任一匹配即可)

    使用方式:
        @bp.get("/admin/users")
        @require_role("admin")
        async def list_users(request):
            ...

        @bp.get("/data")
        @require_role("admin", "expert")
        async def get_data(request):
            ...
    """
    def decorator(f):
        @wraps(f)
        async def decorated_function(request: Request, *args, **kwargs):
            if not getattr(request.ctx, "authenticated", False):
                return json(
                    {"error": "Unauthorized", "message": "需要认证"},
                    status=401,
                )

            user = getattr(request.ctx, "user", {})
            payload = user.get("payload", {}) if isinstance(user.get("payload"), dict) else {}
            user_roles = payload.get("roles", [])

            # 用户角色列表与所需角色有交集即可
            if not set(user_roles) & set(required_roles):
                return json(
                    {"error": "Forbidden", "message": f"需要角色: {', '.join(required_roles)}"},
                    status=403,
                )

            return await f(request, *args, **kwargs)
        return decorated_function
    return decorator
