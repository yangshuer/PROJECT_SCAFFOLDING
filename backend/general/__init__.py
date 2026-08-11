# -*- coding: utf-8 -*-
# @文件说明: 通用组件 — Nacos 服务发现客户端

"""
通用组件

提供 Nacos 服务发现客户端（基于 HTTP API，纯 aiohttp 实现，无 gRPC 依赖）:
- NacosHttpClient: 服务注册 / 注销 / 心跳 / 发现 / 自愈重注册
"""

# HTTP 客户端（脚手架唯一 Nacos 客户端，自愈注册 + 心跳都在此实现）
from .nacos_client import (
    NacosHttpClient,
    get_nacos_http_client,
    close_nacos_http_client,
)

__all__ = [
    "NacosHttpClient",
    "get_nacos_http_client",
    "close_nacos_http_client",
]
