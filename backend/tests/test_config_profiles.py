# -*- coding: utf-8 -*-
# @文件说明: config profiles 配置档机制单元测试（纯函数，无中间件依赖）

import pytest

from backend.config.config import _resolve_profiles, _has_profile_marker


# ================== 无 profiles 段：零影响 ==================

def test_no_profiles_passthrough():
    raw = {
        "server": {"port": 8080},
        "demo_app": {"timeout": 30},
    }
    assert _resolve_profiles(raw) == raw
    assert not _has_profile_marker(raw)


# ================== 标记合并：继承 + 调用点优先 ==================

def test_profile_merge_caller_overrides():
    raw = {
        "profiles": {
            "active": "standard",
            "standard": {"timeout": 30, "retries": 3},
            "aggressive": {"timeout": 10, "retries": 5},
        },
        "client": {"use_profile": True, "timeout": 60},
    }
    resolved = _resolve_profiles(raw)
    # timeout 用调用点的 60，retries 继承 standard 的 3，标记键被移除
    assert resolved["client"] == {"timeout": 60, "retries": 3}
    # profiles 段自身原样保留
    assert resolved["profiles"]["active"] == "standard"


def test_profile_switch_by_active_only():
    raw = {
        "profiles": {
            "active": "aggressive",
            "standard": {"timeout": 30, "retries": 3},
            "aggressive": {"timeout": 10, "retries": 5},
        },
        "client": {"use_profile": True},
    }
    resolved = _resolve_profiles(raw)
    assert resolved["client"] == {"timeout": 10, "retries": 5}


def test_profile_merge_nested_and_in_list():
    raw = {
        "profiles": {
            "active": "standard",
            "standard": {"timeout": 30},
        },
        "outer": {
            "inner": {"use_profile": True},
            "items": [{"use_profile": True, "name": "a"}],
        },
    }
    resolved = _resolve_profiles(raw)
    assert resolved["outer"]["inner"] == {"timeout": 30}
    assert resolved["outer"]["items"] == [{"timeout": 30, "name": "a"}]


# ================== fail-fast ==================

def test_marker_without_profiles_raises():
    raw = {"client": {"use_profile": True}}
    with pytest.raises(ValueError, match="缺少 profiles 配置块"):
        _resolve_profiles(raw)


def test_invalid_active_raises():
    raw = {
        "profiles": {"standard": {"timeout": 30}},
        "client": {"use_profile": True},
    }
    with pytest.raises(ValueError, match="profiles.active 无效"):
        _resolve_profiles(raw)
