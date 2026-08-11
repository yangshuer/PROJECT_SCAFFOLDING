# -*- coding: utf-8 -*-
# @文件说明: 项目统一时区工具（北京时间 aware）

"""
项目统一时区工具。
约定（全项目统一采用北京时间）:
- 全项目 datetime 一律使用 **aware 北京时间**（Asia/Shanghai）。
- DB 层 DateTime 列统一为 ``DateTime(timezone=True)``（PostgreSQL ``timestamptz``），
  asyncpg 读出即为 aware；写入/比较一律用本模块的 ``now_beijing()`` / ``to_beijing()``。
- 禁止再散写 ``datetime.utcnow()`` / ``datetime.now()`` / ``ZoneInfo("Asia/Shanghai")`` /
  ``timedelta(hours=8)``，统一从这里引用。
"""

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

# 北京时区（全项目唯一时区常量）
BEIJING_TZ = ZoneInfo("Asia/Shanghai")
# UTC 时区（归一历史 naive 数据时使用）
UTC_TZ = timezone.utc


def now_beijing() -> datetime:
    """当前 aware 北京时间。替代散落的 ``datetime.utcnow()`` / ``datetime.now()``。"""
    return datetime.now(BEIJING_TZ)


def to_beijing(dt: datetime) -> datetime:
    """
    将任意 datetime 归一为 aware 北京时间。

    - **aware**：转北京时区。
    - **naive**：视为 UTC（与项目历史 ``default=datetime.utcnow`` 语义一致），附加 UTC 后转北京。

    适用于：归一历史 DB 读出的 naive 值、UTC 来源的时间、asyncpg 读出的 aware UTC 值。
    返回值始终带 ``tzinfo=BEIJING_TZ``。
    """
    if dt.tzinfo is None:
        # naive 视为 UTC（历史数据由 datetime.utcnow 写入）
        dt = dt.replace(tzinfo=UTC_TZ)
    return dt.astimezone(BEIJING_TZ)


def naive_as_beijing(dt: datetime) -> datetime:
    """
    将 naive datetime 视为北京时间（直接附加 BEIJING_TZ）；aware 则转北京。

    适用于：**用户/前端传入的「北京时间」naive 字符串**
    （如 ``datetime.fromisoformat("2026-06-01")``），此类输入语义是「北京时间的某时刻」，
    不应再 +8 小时。
    """
    if dt.tzinfo is None:
        return dt.replace(tzinfo=BEIJING_TZ)
    return dt.astimezone(BEIJING_TZ)
