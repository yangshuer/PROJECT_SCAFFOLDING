# -*- coding: utf-8 -*-
# @时间: 2026-03-26
# @开发者: yangshuer
# @文件说明: 邮件任务
"""
邮件任务模块

定义邮件相关的异步任务，使用 email_broker (email 队列)。

使用示例:
    from backend.apps.async_task.tasks.email import send_email

    # 发送邮件
    task = await send_email.kiq(
        to="user@example.com",
        subject="Welcome",
        body="Hello!",
    )

    # 等待结果
    result = await task.get(timeout=30)
"""

import asyncio
import logging
from typing import Optional

from taskiq import TaskiqDepends

from backend.apps.async_task import email_broker as broker
from backend.apps.async_task.limiter import ConcurrencyLimiter
from backend.apps.common.email.sender import _send_email_sync

logger = logging.getLogger(__name__)


@broker.task(
    task_name="email:send",
    retry_on_error=True,
    max_retries=3,
)
async def send_email(
    to: str,
    subject: str,
    body: str,
    html: Optional[str] = None,
    # 限制全局最多 50 个邮件并发发送
    _limiter: None = TaskiqDepends(ConcurrencyLimiter(limit=50)),
) -> dict:
    """
    发送邮件

    Args:
        to: 收件人邮箱地址
        subject: 邮件主题
        body: 邮件正文 (纯文本)
        html: 邮件正文 (HTML 格式，可选)

    Returns:
        发送结果 {"success": True, "to": to}

    Example:
        task = await send_email.kiq(
            to="user@example.com",
            subject="Welcome",
            body="Welcome to our service!",
        )
    """
    logger.info(f"Sending email to {to}: {subject}")

    loop = asyncio.get_event_loop()
    result = await loop.run_in_executor(
        None, _send_email_sync, to, subject, html or "", body,
    )

    if not result:
        raise RuntimeError(f"Failed to send email to {to}")

    logger.info(f"Email sent successfully to {to}")

    return {
        "success": True,
        "to": to,
        "subject": subject,
    }


@broker.task(
    task_name="email:send_batch",
    retry_on_error=True,
    max_retries=2,
)
async def send_batch_emails(
    recipients: list[dict],
    subject_template: str,
    body_template: str,
    # 限制批量邮件的并发数较低
    _limiter: None = TaskiqDepends(ConcurrencyLimiter(limit=10)),
) -> dict:
    """
    批量发送邮件

    Args:
        recipients: 收件人列表，每项包含 {"email": str, "name": str, ...}
        subject_template: 主题模板
        body_template: 正文模板

    Returns:
        发送统计 {"total": N, "success": M, "failed": K}
    """
    logger.info(f"Starting batch email send: {len(recipients)} recipients")

    success_count = 0
    failed_count = 0

    for recipient in recipients:
        try:
            email = recipient.get("email")

            # 渲染模板 (recipient 中已包含所有需要的字段)
            subject = subject_template.format(**recipient)
            body = body_template.format(**recipient)

            # 发送单个邮件 (通过任务链)
            await send_email.kiq(email, subject, body)
            success_count += 1

        except Exception as e:
            logger.error(f"Failed to send to {recipient.get('email')}: {e}")
            failed_count += 1

    return {
        "total": len(recipients),
        "success": success_count,
        "failed": failed_count,
    }


__all__ = [
    "send_email",
    "send_batch_emails",
]