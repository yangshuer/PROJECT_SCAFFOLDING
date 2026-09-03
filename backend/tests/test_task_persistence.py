# -*- coding: utf-8 -*-
# @文件说明: TaskPersistenceMiddleware 测试（重试 upsert + worker 崩溃对账），内存 SQLite

from datetime import timedelta

import pytest
from taskiq.message import TaskiqMessage

from backend.apps.async_task.middlewares.persistence import TaskPersistenceMiddleware
from backend.apps.async_task.models.task_record import TaskRecord
from backend.apps.common.utils.time import now_beijing


def _middleware(**kwargs) -> TaskPersistenceMiddleware:
    mw = TaskPersistenceMiddleware(**kwargs)
    mw.broker = None  # _get_broker_name 兜底返回 unknown
    return mw


def _message(task_id: str) -> TaskiqMessage:
    return TaskiqMessage(
        task_id=task_id,
        task_name="email:send",
        labels={"request_id": "test-rid"},
        args=[],
        kwargs={"to": "a@example.com"},
    )


async def _insert_record(factory, *, task_id: str, status: str, updated_at) -> str:
    """直接插一条任务记录，返回 record id"""
    async with factory() as session:
        record = TaskRecord(
            id=str(_insert_record._seq),
            task_id=task_id,
            task_name="email:send",
            broker_name="email",
            status=status,
            started_at=updated_at,
            created_at=updated_at,
            updated_at=updated_at,
        )
        _insert_record._seq += 1
        session.add(record)
        await session.commit()
        return record.id


_insert_record._seq = 1000


# ================== 重试 upsert ==================

@pytest.mark.asyncio
async def test_pre_execute_retry_resets_existing_record(db_factory):
    """重试轮次同 task_id 再入：不撞唯一约束，重置既有记录为 running 并累计 retry_count"""
    mw = _middleware()

    await mw.pre_execute(_message("task-retry-1"))
    await mw.on_error(_message("task-retry-1"), None, RuntimeError("boom"))  # 首轮失败

    # 重试：同 task_id 再跑 pre_execute —— 修复前这里 UniqueViolation
    await mw.pre_execute(_message("task-retry-1"))

    from sqlalchemy import select

    async with db_factory() as session:
        records = (
            (await session.execute(select(TaskRecord).where(TaskRecord.task_id == "task-retry-1")))
            .scalars()
            .all()
        )
        assert len(records) == 1  # 只有一条，未重复插入
        r = records[0]
        assert r.status == "running"
        assert r.retry_count == 1
        assert r.error_type is None and r.error_message is None
        assert r.completed_at is None
    # 映射指向既有记录，后续 post_execute 能正常更新
    assert "task-retry-1" in mw._record_ids


# ================== 启动对账 ==================

@pytest.mark.asyncio
async def test_startup_reconciles_stale_running(db_factory):
    """超时 running 记录被标 failed；新近 running 与非 running 记录不受影响"""
    old = now_beijing() - timedelta(minutes=120)
    fresh = now_beijing() - timedelta(minutes=5)

    stale_id = await _insert_record(db_factory, task_id="t-stale", status="running", updated_at=old)
    await _insert_record(db_factory, task_id="t-fresh", status="running", updated_at=fresh)
    await _insert_record(db_factory, task_id="t-done-old", status="completed", updated_at=old)

    mw = _middleware(stale_running_minutes=30)
    await mw.startup()

    from sqlalchemy import select

    async with db_factory() as session:
        by_id = {
            r.task_id: r
            for r in (await session.execute(select(TaskRecord))).scalars().all()
        }
        assert by_id["t-stale"].status == "failed"
        assert by_id["t-stale"].error_type == "WorkerCrash"
        assert by_id["t-stale"].completed_at is not None
        assert by_id["t-fresh"].status == "running"  # 未超时不动
        assert by_id["t-done-old"].status == "completed"  # 非 running 不动
