# -*- coding: utf-8 -*-
# @文件说明: 共享数据库引擎 + Session 工厂（全后端唯一数据库入口）

"""
共享数据库模块 — 统一管理 async engine 和 session factory。

所有 Sanic 业务服务 + Taskiq 异步任务共用同一 engine，避免各自创建独立
engine 造成连接总数膨胀。池配置统一读 ``Config.database``（顶层段）的
``db_pool_size`` / ``db_max_overflow`` / ``db_pool_recycle``。

使用方式::

    from backend.core.database import session_ctx

    async with session_ctx() as session:
        result = await session.execute(select(User))
        # 退出 with 块时自动 commit；异常自动 rollback
"""

import logging
from contextlib import asynccontextmanager
from urllib.parse import quote_plus

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from backend.config import Config as AppConfig

logger = logging.getLogger(__name__)

_engine = None
_session_factory: async_sessionmaker | None = None


def _build_db_url() -> str:
    """从全局配置构建数据库 URL（asyncpg 驱动）"""
    return (
        f"postgresql+asyncpg://{AppConfig.database.user}:{quote_plus(AppConfig.database.password)}"
        f"@{AppConfig.database.host}:{AppConfig.database.port}/{AppConfig.database.name}"
    )


def get_session_factory(
    db_url: str | None = None,
    pool_size: int | None = None,
    max_overflow: int | None = None,
) -> async_sessionmaker:
    """获取共享 session 工厂（懒加载单例）。

    pool_size / max_overflow 优先级: 显式传参 > ``Config.database.db_pool_size`` > 默认。
    ``pool_recycle`` 回收长期空闲/僵死连接（远程公网 PG 必备，避免池中持有断连）。
    """
    global _engine, _session_factory
    if _session_factory is None:
        url = db_url or _build_db_url()
        if pool_size is None:
            pool_size = getattr(AppConfig.database, "db_pool_size", 10)
        if max_overflow is None:
            max_overflow = getattr(AppConfig.database, "db_max_overflow", 20)
        pool_recycle = getattr(AppConfig.database, "db_pool_recycle", 300)
        _engine = create_async_engine(
            url,
            echo=False,
            pool_size=pool_size,
            max_overflow=max_overflow,
            connect_args={
                "ssl": False,
                "prepared_statement_cache_size": 100,
            },
            pool_pre_ping=True,
            pool_recycle=pool_recycle,
        )
        _session_factory = async_sessionmaker(_engine, expire_on_commit=False)
        logger.info(
            "Shared DB engine created: pool_size=%s, max_overflow=%s, pool_recycle=%s",
            pool_size, max_overflow, pool_recycle,
        )
    return _session_factory


def get_session() -> AsyncSession:
    """获取数据库 session（调用方自行 commit/close）"""
    return get_session_factory()()


@asynccontextmanager
async def session_ctx():
    """返回可 async with 的 session 上下文，自动 commit/rollback。

    正常退出 → commit；抛异常 → rollback 并 re-raise；最终 close。
    业务 handler / service 推荐用此上下文管理事务。
    """
    session = get_session()
    try:
        yield session
        await session.commit()
    except Exception:
        await session.rollback()
        raise
    finally:
        await session.close()


async def reset_engine():
    """重置数据库引擎（测试用）"""
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _session_factory = None
