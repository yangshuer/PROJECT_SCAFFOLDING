# -*- coding: utf-8 -*-
# @文件说明: demo_app 配置加载

"""
demo_app 模块配置
从 backend/config/{env}_config.yaml 的 demo_app 配置块读取。

数据库连接（core.database 共享 engine）、JWT（common/auth/token 读 security.jwt）
均在各自模块内直接读取全局配置，此处只保留 demo_app 自有的服务器与注册配置。
"""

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

# Nacos 注册配置
NACOS_REGISTRATION: dict = _demo_app_config.get("nacos_registration", {})
