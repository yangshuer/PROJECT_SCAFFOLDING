# -*- coding: utf-8 -*-
# @时间: 2026-03-21
# @开发者: yangshuer
# @文件说明:
"""
安全模块

提供 API 认证和速率限制功能
"""

from .auth import AuthMiddleware, require_auth, optional_auth
from .rate_limiter import RateLimiter, rate_limit

from .config import SecurityConfig, RateLimitConfig

__all__ = [
    "AuthMiddleware",
    "require_auth",
    "optional_auth",
    "RateLimiter",
    "rate_limit",
    "SecurityConfig",
    "RateLimitConfig",
]
