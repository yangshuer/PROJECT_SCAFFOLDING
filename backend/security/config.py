# -*- coding: utf-8 -*-
# @时间: 2026-03-21
# @开发者: yangshuer
# @文件说明:
"""
安全模块配置

定义认证和速率限制的配置类
"""
from typing import Optional, List, Dict, Any
from dataclasses import dataclass, field


@dataclass
class RateLimitConfig:
    """速率限制配置"""

    enabled: bool = True
    default_requests: int = 100
    default_window: int = 60
    strategy: str = "sliding_window"  # fixed_window | sliding_window
    key_prefix: str = "rl"
    excluded_paths: List[str] = field(default_factory=lambda: ["/health", "/metrics"])
    whitelisted_ips: List[str] = field(default_factory=lambda: ["127.0.0.1"])
    per_endpoint_limits: Dict[str, Dict[str, int]] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, config: Dict[str, Any]) -> "RateLimitConfig":
        """从字典创建配置"""
        return cls(
            enabled=config.get("enabled", True),
            default_requests=config.get("default_requests", 100),
            default_window=config.get("default_window", 60),
            strategy=config.get("strategy", "sliding_window"),
            key_prefix=config.get("key_prefix", "rl"),
            excluded_paths=config.get("excluded_paths", ["/health", "/metrics"]),
            whitelisted_ips=config.get("whitelisted_ips", ["127.0.0.1"]),
            per_endpoint_limits=config.get("per_endpoint_limits", {})
        )


@dataclass
class APIKeyConfig:
    """API Key 配置"""

    name: str
    key: str
    permissions: List[str] = field(default_factory=list)


@dataclass
class JWTConfig:
    """JWT 配置"""

    secret: str
    algorithm: str = "HS256"
    expire_seconds: int = 3600


@dataclass
class SecurityConfig:
    """安全配置"""

    enabled: bool = True
    api_keys: List[APIKeyConfig] = field(default_factory=list)
    jwt: Optional[JWTConfig] = None
    excluded_paths: List[str] = field(default_factory=lambda: ["/health", "/metrics"])

    @classmethod
    def from_dict(cls, config: Dict[str, Any]) -> "SecurityConfig":
        """从字典创建配置"""
        api_keys = []
        for key_info in config.get("api_keys", []):
            api_keys.append(APIKeyConfig(
                name=key_info.get("name", ""),
                key=key_info.get("key", ""),
                permissions=key_info.get("permissions", [])
            ))

        jwt_config = None
        jwt_data = config.get("jwt")
        if jwt_data:
            jwt_config = JWTConfig(
                secret=jwt_data.get("secret", ""),
                algorithm=jwt_data.get("algorithm", "HS256"),
                expire_seconds=jwt_data.get("expire_seconds", 3600)
            )

        return cls(
            enabled=config.get("enabled", True),
            api_keys=api_keys,
            jwt=jwt_config,
            excluded_paths=config.get("excluded_paths", ["/health", "/metrics"])
        )
