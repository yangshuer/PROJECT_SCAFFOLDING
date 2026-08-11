# -*- coding: utf-8 -*-
# @文件说明: demo_app 异步任务投递示例 — POST /api/demo/tasks/seed

"""
演示 Taskiq 异步任务链路：
- HTTP handler 接收请求 → .kiq() 把任务投递到 email 队列 → 立即返回 task_id
- email_broker worker 异步消费 → TaskPersistenceMiddleware 把执行记录写入 task_records 表

验证：tail logs/tasks.log 见 email 任务执行；task_records 表见一条记录。
"""

from sanic import Blueprint, Request
from sanic.response import json as sanic_json

from backend.apps.common.auth.token import require_role

bp = Blueprint("demo_task", url_prefix="/api/demo/tasks")


@bp.post("/seed")
@require_role("user")
async def seed_task(request: Request):
    """投递一封示例邮件任务到 email 队列（演示异步任务投递链路）"""
    from backend.apps.async_task.tasks.email import send_email

    user = request.ctx.user
    to = request.json.get("to", "demo@example.com") if request.json else "demo@example.com"
    subject = request.json.get("subject", "Scaffold 异步任务示例") if request.json else "Scaffold 异步任务示例"
    body = request.json.get(
        "body",
        f"用户 {user.get('id')} 通过 demo_app 触发了一次异步邮件任务（TaskPersistenceMiddleware 会落 task_records）。",
    ) if request.json else "Scaffold 异步任务示例正文"

    task = await send_email.kiq(to=to, subject=subject, body=body)

    return sanic_json({
        "status": "queued",
        "task_id": task.task_id,
        "queue": "email",
        "to": to,
    })
