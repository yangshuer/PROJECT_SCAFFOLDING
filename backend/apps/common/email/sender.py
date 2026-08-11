# -*- coding: utf-8 -*-
# @文件说明: 异步邮件发送 — 通过 run_in_executor 包装同步 SMTP_SSL 调用

"""
邮件发送服务:
- SMTP_SSL 同步发送，用 asyncio 事件循环的 executor 包装避免阻塞
- 配置从 ``Config.apps.email`` 读取
"""

import asyncio
import logging
from smtplib import SMTP_SSL
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.header import Header

from backend.config import Config
from backend.apps.common.email.templates import get_verification_code_html, get_verification_code_text

logger = logging.getLogger(__name__)


def _get_email_config() -> dict:
    """获取邮件配置"""
    apps_cfg = getattr(Config, "apps", {})
    if hasattr(apps_cfg, "get"):
        return apps_cfg.get("email", {})
    return getattr(apps_cfg, "email", {})


def _send_email_sync(to_email: str, subject: str, html_content: str, text_content: str) -> bool:
    """
    同步发送邮件 (SMTP_SSL)

    Returns:
        True 表示发送成功
    Raises:
        Exception 发送失败
    """
    cfg = _get_email_config()
    host = cfg.get("smtp_host", "smtp.example.com") if hasattr(cfg, "get") else getattr(cfg, "smtp_host", "smtp.example.com")
    port = cfg.get("smtp_port", 465) if hasattr(cfg, "get") else getattr(cfg, "smtp_port", 465)
    user = cfg.get("smtp_user", "") if hasattr(cfg, "get") else getattr(cfg, "smtp_user", "")
    pwd = cfg.get("smtp_password", "") if hasattr(cfg, "get") else getattr(cfg, "smtp_password", "")
    sender_name = cfg.get("sender_name", "YourApp") if hasattr(cfg, "get") else getattr(cfg, "sender_name", "YourApp")

    msg = MIMEMultipart("alternative")
    msg["Subject"] = Header(subject, "utf-8")
    msg["From"] = user
    msg["To"] = to_email

    msg.attach(MIMEText(text_content, "plain", "utf-8"))
    msg.attach(MIMEText(html_content, "html", "utf-8"))

    smtp = SMTP_SSL(host, port)
    try:
        smtp.login(user, pwd)
        smtp.sendmail(user, [to_email], msg.as_string())
        return True
    finally:
        smtp.quit()


async def send_verification_email(to_email: str, code: str, expire_minutes: int = 5) -> bool:
    """
    异步发送验证码邮件

    Args:
        to_email: 收件人邮箱
        code: 验证码
        expire_minutes: 过期时间（分钟）

    Returns:
        True 表示发送成功
    """
    subject = "【YourApp】验证码"
    html = get_verification_code_html(code, expire_minutes)
    text = get_verification_code_text(code, expire_minutes)

    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(
        None,
        _send_email_sync,
        to_email, subject, html, text,
    )
