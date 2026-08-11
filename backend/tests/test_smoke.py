# -*- coding: utf-8 -*-
# @文件说明: 纯单元冒烟测试（无需 PG/Redis/RabbitMQ，验证脚手架基建可用）

import pytest

from backend.apps.common.auth.password import hash_password, verify_password
from backend.apps.common.auth.token import (
    create_access_token,
    decode_access_token,
)
from backend.apps.common.utils.time import now_beijing, to_beijing, naive_as_beijing, BEIJING_TZ
from backend.apps.demo_app.schemas.todo import TodoCreate
from backend.core.cache.cache import _make_cache_key, TTL_MEDIUM


# ================== 密码哈希 ==================

def test_password_roundtrip():
    h = hash_password("s3cret-pw")
    assert h != "s3cret-pw"
    assert verify_password("s3cret-pw", h)
    assert not verify_password("wrong", h)


# ================== JWT ==================

def test_jwt_roundtrip():
    token = create_access_token(user_id="u-123", roles=["user"])
    payload = decode_access_token(token)
    assert payload is not None
    assert payload["sub"] == "u-123"
    assert payload["roles"] == ["user"]


def test_jwt_invalid_returns_none():
    assert decode_access_token("not-a-jwt") is None


# ================== 时区工具 ==================

def test_now_beijing_is_aware():
    dt = now_beijing()
    assert dt.tzinfo is not None
    assert str(dt.tzinfo) == str(BEIJING_TZ)


def test_naive_as_beijing_no_extra_offset():
    from datetime import datetime
    naive = datetime(2026, 7, 23, 12, 0, 0)
    bj = naive_as_beijing(naive)
    # naive 视为北京，不应 +8
    assert bj.hour == 12


def test_to_beijing_naive_treated_as_utc():
    from datetime import datetime
    naive = datetime(2026, 7, 23, 4, 0, 0)
    bj = to_beijing(naive)
    # naive 视为 UTC，+8 → 12:00
    assert bj.hour == 12


# ================== 缓存 key ==================

def test_cache_key_sorted_and_prefixed():
    key = _make_cache_key("todos:list", {"user_id": "abc", "z": None})
    assert key.startswith("api:todos:list:")
    # None 值被过滤
    assert "z=None" not in key


# ================== Pydantic schema ==================

def test_todo_create_validates_title_length():
    with pytest.raises(Exception):
        TodoCreate(title="")  # min_length=1
    TodoCreate(title="买牛奶")  # 合法
