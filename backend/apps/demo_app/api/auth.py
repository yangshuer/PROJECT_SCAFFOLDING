# -*- coding: utf-8 -*-
# @文件说明: demo_app 认证 API — 注册/登录/刷新/登出

from sanic import Blueprint, Request
from sanic.response import json as sanic_json

from backend.core.database import session_ctx
from backend.apps.demo_app.schemas.auth import (
    LoginRequest,
    LoginResponse,
    LogoutRequest,
    MessageResponse,
    RefreshTokenRequest,
    RefreshTokenResponse,
    RegisterRequest,
    RegisterResponse,
    UserInfoResponse,
)

bp = Blueprint("demo_auth", url_prefix="/api/demo/auth")


@bp.post("/register")
async def register(request: Request):
    """用户注册（公开端点，已在 security.excluded_paths 放行）"""
    body = RegisterRequest(**request.json)
    async with session_ctx() as session:
        from backend.apps.demo_app.service.auth_service import register as do_register, DuplicateError

        try:
            user = await do_register(
                session=session,
                email=body.email,
                password=body.password,
                nickname=body.nickname,
            )
        except DuplicateError as e:
            return sanic_json({"error": "Conflict", "message": str(e)}, status=409)

        resp = RegisterResponse(
            id=str(user.id),
            email=user.email,
            nickname=user.nickname,
            created_at=user.created_at,
        )
        return sanic_json(resp.model_dump(mode="json"), status=201)


@bp.post("/login")
async def login(request: Request):
    """邮箱+密码登录（公开端点）"""
    body = LoginRequest(**request.json)
    ip = request.remote_addr or request.ip
    device = request.headers.get("User-Agent", "")[:255]

    async with session_ctx() as session:
        from backend.apps.demo_app.service.auth_service import authenticate, AuthenticationError

        try:
            user, access_token, refresh_token = await authenticate(
                session=session,
                email=body.email,
                password=body.password,
                ip_address=ip,
                device_info=device,
            )
        except AuthenticationError as e:
            return sanic_json({"error": "Unauthorized", "message": str(e)}, status=401)

        resp = LoginResponse(
            access_token=access_token,
            refresh_token=refresh_token,
            user=UserInfoResponse.model_validate_user(user),
        )
        return sanic_json(resp.model_dump(mode="json"))


@bp.post("/refresh-token")
async def refresh_token(request: Request):
    """刷新 Token（公开端点）"""
    body = RefreshTokenRequest(**request.json)
    ip = request.remote_addr or request.ip

    async with session_ctx() as session:
        from backend.apps.demo_app.service.auth_service import refresh_access_token, AuthenticationError

        try:
            new_access, new_refresh = await refresh_access_token(
                session=session,
                raw_refresh_token=body.refresh_token,
                ip_address=ip,
            )
        except AuthenticationError as e:
            return sanic_json({"error": "Unauthorized", "message": str(e)}, status=401)

        resp = RefreshTokenResponse(access_token=new_access, refresh_token=new_refresh)
        return sanic_json(resp.model_dump(mode="json"))


@bp.post("/logout")
async def logout(request: Request):
    """登出（撤销指定 refresh token）。需登录。"""
    # AuthMiddleware 已校验；request.ctx.user 由 JWT 中间件注入
    if not getattr(request.ctx, "authenticated", False):
        return sanic_json({"error": "Unauthorized", "message": "需要认证"}, status=401)

    body = LogoutRequest(**request.json)
    async with session_ctx() as session:
        from backend.apps.demo_app.service.auth_service import logout as do_logout

        ok = await do_logout(session=session, raw_refresh_token=body.refresh_token)
        return sanic_json(
            MessageResponse(status="logged_out" if ok else "token_not_found").model_dump(mode="json")
        )
