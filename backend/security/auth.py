# -*- coding: utf-8 -*-
# @时间: 2026-03-21
# @开发者: yangshuer
# @文件说明:
"""
API 认证中间件

支持两种认证方式:
1. API Key 认证 - 适用于服务间调用
2. JWT 认证 - 适用于用户认证

使用示例:
    from security.auth import AuthMiddleware, require_auth

    # 注册中间件
    auth = AuthMiddleware(app, config)

    # 在路由上使用装饰器
    @app.route("/api/protected")
    @require_auth
    async def protected_route(request):
        user = request.ctx.user
        return {"user_id": user["id"]}
"""
import logging
import time
import hashlib
import hmac
from typing import Optional, Dict, Any, Callable, List
from functools import wraps

from sanic import Request, Sanic, HTTPResponse
from sanic.response import json

logger = logging.getLogger(__name__)


class AuthenticationError(Exception):
    """认证错误"""
    pass


class AuthMiddleware:
    """
    认证中间件

    支持:
    - API Key 认证 (X-API-Key header)
    - JWT 认证 (Authorization: Bearer <token>)

    配置示例 (config.yaml):
        security:
          api_keys:
            - name: "service-a"
              key: "sk_live_xxxx"
              permissions: ["read", "write"]
            - name: "admin"
              key: "sk_admin_xxxx"
              permissions: ["read", "write", "admin"]
          jwt:
            secret: "your-jwt-secret"
            algorithm: "HS256"
            expire_seconds: 3600
          excluded_paths:
            - "/health"
            - "/api/public/*"
    """

    def __init__(
        self,
        app: Sanic,
        api_keys: Optional[List[Dict[str, Any]]] = None,
        jwt_secret: Optional[str] = None,
        jwt_algorithm: str = "HS256",
        excluded_paths: Optional[List[str]] = None,
        enabled: bool = True
    ):
        """
        初始化认证中间件

        Args:
            app: Sanic 应用实例
            api_keys: API Key 列表，格式: [{"name": str, "key": str, "permissions": list}]
            jwt_secret: JWT 密钥
            jwt_algorithm: JWT 算法
            excluded_paths: 排除认证的路径列表（支持通配符 *）
            enabled: 是否启用认证
        """
        self.app = app
        self.api_keys = api_keys or []
        self.jwt_secret = jwt_secret
        self.jwt_algorithm = jwt_algorithm
        self.excluded_paths = excluded_paths or ["/health", "/metrics"]
        self.enabled = enabled

        # 构建 API Key 查找表
        self._api_key_map: Dict[str, Dict[str, Any]] = {}
        for key_info in self.api_keys:
            self._api_key_map[key_info["key"]] = key_info

        # 注册中间件
        if self.enabled:
            self._register_middleware()
            logger.info(
                f"认证中间件已启用 - "
                f"api_keys={len(self.api_keys)}, "
                f"jwt_enabled={jwt_secret is not None}, "
                f"excluded_paths={len(self.excluded_paths)}"
            )
        else:
            logger.warning("认证中间件已禁用")

    def _register_middleware(self):
        """注册 Sanic 中间件"""

        @self.app.middleware("request")
        async def auth_middleware(request: Request):
            # 检查是否在排除路径中
            if self._is_excluded_path(request.path):
                return

            # 尝试认证
            try:
                user = await self._authenticate(request)
                request.ctx.user = user
                request.ctx.authenticated = True
            except AuthenticationError as e:
                request.ctx.authenticated = False
                return json(
                    {"error": "Unauthorized", "message": str(e)},
                    status=401
                )

    def _is_excluded_path(self, path: str) -> bool:
        """检查路径是否在排除列表中"""
        for excluded in self.excluded_paths:
            if excluded.endswith("*"):
                # 通配符匹配
                prefix = excluded[:-1]
                if path.startswith(prefix):
                    return True
            elif path == excluded:
                return True
        return False

    async def _authenticate(self, request: Request) -> Dict[str, Any]:
        """
        认证请求

        优先级: API Key > JWT

        Returns:
            用户信息字典

        Raises:
            AuthenticationError: 认证失败
        """
        # 1. 尝试 API Key 认证
        api_key = request.headers.get("X-API-Key")
        if api_key:
            return self._verify_api_key(api_key)

        # 2. 尝试 JWT 认证
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            token = auth_header[7:]
            return await self._verify_jwt(token)

        raise AuthenticationError("缺少认证凭据")

    def _verify_api_key(self, api_key: str) -> Dict[str, Any]:
        """
        验证 API Key

        Args:
            api_key: API Key 字符串

        Returns:
            用户信息
        """
        # 使用常量时间比较防止时序攻击
        for stored_key, key_info in self._api_key_map.items():
            if hmac.compare_digest(api_key, stored_key):
                return {
                    "id": key_info["name"],
                    "type": "api_key",
                    "permissions": key_info.get("permissions", [])
                }

        raise AuthenticationError("无效的 API Key")

    async def _verify_jwt(self, token: str) -> Dict[str, Any]:
        """
        验证 JWT Token

        Args:
            token: JWT Token 字符串

        Returns:
            用户信息
        """
        if not self.jwt_secret:
            raise AuthenticationError("JWT 认证未配置")

        try:
            import jwt
            payload = jwt.decode(
                token,
                self.jwt_secret,
                algorithms=[self.jwt_algorithm],
                leeway=30,
            )

            return {
                "id": payload.get("sub") or payload.get("user_id"),
                "type": "jwt",
                "permissions": payload.get("permissions", []),
                "payload": payload
            }

        except jwt.InvalidTokenError as e:
            raise AuthenticationError(f"无效的 Token: {str(e)}")

    def generate_jwt(
        self,
        user_id: str,
        permissions: Optional[List[str]] = None,
        expire_seconds: int = 3600,
        **extra_claims
    ) -> str:
        """
        生成 JWT Token

        Args:
            user_id: 用户 ID
            permissions: 权限列表
            expire_seconds: 过期时间（秒）
            **extra_claims: 额外的 claims

        Returns:
            JWT Token 字符串
        """
        if not self.jwt_secret:
            raise ValueError("JWT 密钥未配置")

        import jwt

        payload = {
            "sub": user_id,
            "iat": int(time.time()),
            "exp": int(time.time()) + expire_seconds,
            "permissions": permissions or []
        }
        payload.update(extra_claims)

        token = jwt.encode(payload, self.jwt_secret, algorithm=self.jwt_algorithm)
        return token


def require_auth(permission: Optional[str] = None):
    """
    认证装饰器

    用于保护需要认证的路由

    Args:
        permission: 需要的权限（可选）

    使用示例:
        @app.route("/api/admin")
        @require_auth(permission="admin")
        async def admin_route(request):
            return {"message": "Welcome, admin"}
    """
    def decorator(f: Callable):
        @wraps(f)
        async def decorated_function(request: Request, *args, **kwargs):
            # 检查是否已认证
            if not getattr(request.ctx, "authenticated", False):
                return json(
                    {"error": "Unauthorized", "message": "需要认证"},
                    status=401
                )

            # 检查权限
            if permission:
                user = request.ctx.user
                user_permissions = user.get("permissions", [])
                if permission not in user_permissions and "*" not in user_permissions:
                    return json(
                        {"error": "Forbidden", "message": f"需要权限: {permission}"},
                        status=403
                    )

            return await f(request, *args, **kwargs)
        return decorated_function
    return decorator


def optional_auth(f: Callable):
    """
    可选认证装饰器

    如果提供了认证信息则验证，但不强制要求

    使用示例:
        @app.route("/api/data")
        @optional_auth
        async def data_route(request):
            if request.ctx.authenticated:
                # 返回私有数据
                return {"private": True}
            else:
                # 返回公开数据
                return {"private": False}
    """
    @wraps(f)
    async def decorated_function(request: Request, *args, **kwargs):
        # 认证信息已在中间件中处理
        return await f(request, *args, **kwargs)
    return decorated_function
