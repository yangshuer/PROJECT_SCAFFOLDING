# -*- coding: utf-8 -*-
# @文件说明: demo_app 服务层 DB 测试（内存 SQLite，验证 session_ctx + CRUD + 认证）

import uuid

import pytest

from backend.core.database import session_ctx
from backend.apps.demo_app.service import auth_service, todo_service


@pytest.mark.unit
async def test_register_and_authenticate(db_factory):
    """注册 → 登录 → 拿到 token"""
    async with session_ctx() as session:
        user = await auth_service.register(
            session, email="a@b.com", password="p@ssw0rd!", nickname="张三"
        )
        assert user.email == "a@b.com"
        assert user.roles == ["user"]
        uid = str(user.id)

    async with session_ctx() as session:
        user, access, refresh = await auth_service.authenticate(
            session, email="a@b.com", password="p@ssw0rd!"
        )
        assert str(user.id) == uid
        assert access  # JWT 非空
        assert refresh  # opaque refresh token 非空


@pytest.mark.unit
async def test_register_duplicate_raises(db_factory):
    async with session_ctx() as session:
        await auth_service.register(session, email="dup@b.com", password="p@ssw0rd!", nickname="A")
    with pytest.raises(auth_service.DuplicateError):
        async with session_ctx() as session:
            await auth_service.register(session, email="dup@b.com", password="p@ssw0rd!", nickname="B")


@pytest.mark.unit
async def test_todo_crud_isolated_by_user(db_factory):
    """两个用户的 Todo 互不可见（验证 user_id 隔离）"""
    uid_a = str(uuid.uuid4())
    uid_b = str(uuid.uuid4())

    # 各建一条
    async with session_ctx() as session:
        await todo_service.create_todo(session, uuid.UUID(uid_a), "A 的待办")
    async with session_ctx() as session:
        await todo_service.create_todo(session, uuid.UUID(uid_b), "B 的待办")

    # A 只看到自己的
    async with session_ctx() as session:
        todos_a = await todo_service.list_todos(session, uuid.UUID(uid_a))
    assert len(todos_a) == 1
    assert todos_a[0].title == "A 的待办"

    # 更新 + 删除
    tid = str(todos_a[0].id)
    async with session_ctx() as session:
        updated = await todo_service.update_todo(
            session, uuid.UUID(uid_a), uuid.UUID(tid), done=True
        )
    assert updated.done is True

    async with session_ctx() as session:
        ok = await todo_service.delete_todo(session, uuid.UUID(uid_a), uuid.UUID(tid))
    assert ok is True

    # B 的待办不受影响
    async with session_ctx() as session:
        todos_b = await todo_service.list_todos(session, uuid.UUID(uid_b))
    assert len(todos_b) == 1
