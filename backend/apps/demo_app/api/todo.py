# -*- coding: utf-8 -*-
# @文件说明: demo_app Todo API — 单表 CRUD（演示 @require_role + cached_api）

from uuid import UUID

from sanic import Blueprint, Request
from sanic.response import json as sanic_json

from backend.apps.common.auth.token import require_role
from backend.core.database import session_ctx
from backend.core.cache import cached_api
from backend.apps.demo_app.schemas.todo import TodoCreate, TodoResponse, TodoUpdate
from backend.apps.demo_app.service import todo_service

bp = Blueprint("demo_todo", url_prefix="/api/demo/todos")


def _user_id(request: Request) -> UUID:
    """从 AuthMiddleware 注入的 ctx.user 取 user_id（JWT payload.sub）"""
    return UUID(request.ctx.user["id"])


@bp.get("")
@require_role("user")
@cached_api(
    key_prefix="todos:list",
    ttl=60,
    # key_builder 必须纳入 user_id：列表是用户私有数据，
    # 否则会出现跨用户缓存串号（IDOR 风险）。
    key_builder=lambda request, **kw: {"user_id": request.ctx.user["id"]},
)
async def list_todos(request: Request):
    """列出当前用户的全部 Todo（演示 cached_api 缓存）"""
    uid = _user_id(request)
    async with session_ctx() as session:
        todos = await todo_service.list_todos(session, uid)
    data = [TodoResponse.model_validate_todo(t).model_dump(mode="json") for t in todos]
    return sanic_json(data)


@bp.post("")
@require_role("user")
async def create_todo(request: Request):
    """新建 Todo（写操作不应缓存；此处演示 POST 不走 cached_api）"""
    uid = _user_id(request)
    body = TodoCreate(**request.json)
    async with session_ctx() as session:
        todo = await todo_service.create_todo(session, uid, body.title)
    # 写后让该用户的列表缓存失效，保证下次 GET 拿到最新数据
    await invalidate_my_todos(request)
    return sanic_json(TodoResponse.model_validate_todo(todo).model_dump(mode="json"), status=201)


@bp.put("/<todo_id:uuid>")
@require_role("user")
async def update_todo(request: Request, todo_id: str):
    """更新 Todo（标题/完成状态）"""
    uid = _user_id(request)
    body = TodoUpdate(**request.json)
    async with session_ctx() as session:
        todo = await todo_service.update_todo(
            session, uid, UUID(todo_id), title=body.title, done=body.done
        )
    if todo is None:
        return sanic_json({"error": "Not Found", "message": "待办不存在"}, status=404)
    await invalidate_my_todos(request)
    return sanic_json(TodoResponse.model_validate_todo(todo).model_dump(mode="json"))


@bp.delete("/<todo_id:uuid>")
@require_role("user")
async def delete_todo(request: Request, todo_id: str):
    """删除 Todo"""
    uid = _user_id(request)
    async with session_ctx() as session:
        ok = await todo_service.delete_todo(session, uid, UUID(todo_id))
    if not ok:
        return sanic_json({"error": "Not Found", "message": "待办不存在"}, status=404)
    await invalidate_my_todos(request)
    return sanic_json({"status": "deleted"})


async def invalidate_my_todos(request: Request):
    """失效当前用户的 Todo 列表缓存（写操作后调用）。

    用 invalidate_for 与写键同源派生模式，杜绝手工拼 pattern 拼错。
    """
    from backend.core.cache import invalidate_for
    await invalidate_for("todos:list", user_id=request.ctx.user["id"])
