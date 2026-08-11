# -*- coding: utf-8 -*-
# @文件说明: pytest 共享 fixtures

"""
脚手架测试基建。

- 纯单元测试（password/token/time/schema/cache key）不需要任何中间件，直接跑。
- DB 测试用内存 SQLite（aiosqlite + StaticPool）+ 跨方言类型自动降级
  （_UUIDType→CHAR(36)、_JSONBType→JSON），无需起 PostgreSQL。

注意：_UUIDType 在 SQLite 下落为 CHAR(36)，写入时 id 需传 str(uuid)（不能传 UUID 对象），
否则 String 列 bind 处理器不自动转字符串。参考 test_demo_service_db.py 的用法。
"""

import asyncio

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from sqlalchemy.pool import StaticPool

from backend.core import database as db_mod
from backend.core.db_base import Base


@pytest_asyncio.fixture
async def db_factory():
    """内存 SQLite 异步 session 工厂（替换全局工厂，使 session_ctx() 走 SQLite）。

    setup: 建全部表（task_records + demo users/refresh_tokens/todos）。
    teardown: 还原全局工厂、释放 engine。
    """
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,  # in-memory 必须用 StaticPool 保持单连接
    )
    # 触发所有模型注册到 Base.metadata
    import backend.apps.demo_app.models  # noqa: F401
    import backend.apps.async_task.models.task_record  # noqa: F401
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    factory = async_sessionmaker(engine, expire_on_commit=False)

    # 临时替换全局 session 工厂，使 session_ctx() / get_session() 走 SQLite
    old_engine, old_factory = db_mod._engine, db_mod._session_factory
    db_mod._engine = engine
    db_mod._session_factory = factory
    try:
        yield factory
    finally:
        db_mod._engine = old_engine
        db_mod._session_factory = old_factory
        await engine.dispose()
