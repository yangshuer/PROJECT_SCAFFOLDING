# -*- coding: utf-8 -*-
# @文件说明: Alembic env.py — 单迁移链（脚手架共享表）

import asyncio
import os
import sys
from logging.config import fileConfig

# 确保从 backend/ 目录运行时也能找到 backend 包
_here = os.path.dirname(os.path.abspath(__file__))
_project_root = os.path.normpath(os.path.join(_here, "..", "..", "..", ".."))
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from alembic import context

# 统一 Base（core.db_base.Base 的单 metadata）
from backend.core.db_base import Base

# 导入全部模型模块，使其表注册到 Base.metadata（autogenerate 才能发现）：
# - 异步任务持久化记录
from backend.apps.async_task.models.task_record import TaskRecord  # noqa: F401
# - demo_app 示例业务模型（User / RefreshToken / Todo）
from backend.apps.demo_app.models import user, todo  # noqa: F401

# Alembic Config 对象
config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# 动态构建数据库 URL
from urllib.parse import quote_plus

from backend.config import Config as AppConfig

db = AppConfig.database
_db_url = (
    f"postgresql+asyncpg://{db.user}:{quote_plus(db.password)}"
    f"@{db.host}:{db.port}/{db.name}"
)
# configparser 不支持 % 转义, 所以不能 set_main_option; 直接用在 engine 构建中
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """离线模式 — 生成 SQL 脚本"""
    context.configure(
        url=_db_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        version_table="apps_common_alembic_version",
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        version_table="apps_common_alembic_version",
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """异步在线模式"""
    from sqlalchemy.ext.asyncio import create_async_engine

    connectable = create_async_engine(_db_url, poolclass=pool.NullPool)
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    """在线模式 — 连接数据库执行"""
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
