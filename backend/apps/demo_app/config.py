# -*- coding: utf-8 -*-
# @文件说明: demo_app 配置加载

"""
demo_app 模块配置
从 backend/config/{env}_config.yaml 的 demo_app 配置块读取。
"""

from urllib.parse import quote_plus

from backend.config import Config as AppConfig


def _get_demo_app_config() -> dict:
    """获取 demo_app 配置块"""
    if hasattr(AppConfig, "demo_app"):
        return dict(AppConfig.demo_app)
    return {}


_demo_app_config = _get_demo_app_config()

# 服务器配置
_server_config = _demo_app_config.get("server", {})
SERVER_HOST: str = _server_config.get("host", "0.0.0.0")
SERVER_PORT: int = _server_config.get("port", 8084)
SERVER_DEBUG: bool = _server_config.get("debug", True)

# 数据库 URL (共用全局数据库)
POSTGRES_URL: str = (
    f"postgresql+asyncpg://{AppConfig.database.user}:{quote_plus(AppConfig.database.password)}"
    f"@{AppConfig.database.host}:{AppConfig.database.port}/{AppConfig.database.name}"
)

# 连接池
_concurrency_config = _demo_app_config.get("concurrency", {})
DB_POOL_SIZE: int = _concurrency_config.get("db_pool_size", 10)
DB_MAX_OVERFLOW: int = _concurrency_config.get("db_max_overflow", 5)

# JWT 配置 (共用全局 security.jwt)
_jwt_config = getattr(AppConfig, "security", {})
if hasattr(_jwt_config, "get"):
    JWT_SECRET: str = _jwt_config.get("jwt", {}).get("secret", "change-me")
    JWT_ALGORITHM: str = _jwt_config.get("jwt", {}).get("algorithm", "HS256")
    JWT_EXPIRE_SECONDS: int = _jwt_config.get("jwt", {}).get("expire_seconds", 3600)
else:
    _jwt = getattr(_jwt_config, "jwt", {})
    JWT_SECRET: str = getattr(_jwt, "secret", "change-me")
    JWT_ALGORITHM: str = getattr(_jwt, "algorithm", "HS256")
    JWT_EXPIRE_SECONDS: int = getattr(_jwt, "expire_seconds", 3600)

# Nacos 注册配置
NACOS_REGISTRATION: dict = _demo_app_config.get("nacos_registration", {})
