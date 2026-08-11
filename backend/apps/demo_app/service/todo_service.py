# -*- coding: utf-8 -*-
# @文件说明: demo_app Todo 服务层（单表 CRUD，按 user_id 隔离）

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.apps.demo_app.models.todo import Todo


async def create_todo(session: AsyncSession, user_id: UUID, title: str) -> Todo:
    todo = Todo(user_id=user_id, title=title)
    session.add(todo)
    await session.flush()
    return todo


async def list_todos(session: AsyncSession, user_id: UUID) -> list[Todo]:
    stmt = (
        select(Todo)
        .where(Todo.user_id == user_id)
        .order_by(Todo.created_at.desc())
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def get_todo(session: AsyncSession, user_id: UUID, todo_id: UUID) -> Todo | None:
    stmt = select(Todo).where(Todo.id == todo_id, Todo.user_id == user_id)
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def update_todo(
    session: AsyncSession,
    user_id: UUID,
    todo_id: UUID,
    title: str | None = None,
    done: bool | None = None,
) -> Todo | None:
    todo = await get_todo(session, user_id, todo_id)
    if todo is None:
        return None
    if title is not None:
        todo.title = title
    if done is not None:
        todo.done = done
    await session.flush()
    return todo


async def delete_todo(session: AsyncSession, user_id: UUID, todo_id: UUID) -> bool:
    todo = await get_todo(session, user_id, todo_id)
    if todo is None:
        return False
    await session.delete(todo)
    await session.flush()
    return True
