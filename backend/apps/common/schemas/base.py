# -*- coding: utf-8 -*-
# @时间: 2026-06-15
# @开发者: yangxue
# @文件说明: Pydantic 响应基类 —— datetime 字段统一序列化为 aware 北京时间 ISO

"""
BeijingTimeModel
----------------
包含 datetime 字段的 Response schema 继承本基类后，序列化
(``model_dump`` / ``model_dump_json`` / FastAPI/Sanic JSON 响应) 时所有
datetime 字段统一转为 aware 北京时间 ISO 字符串 ``...+08:00``，
消除 UTC(``+00:00``) 与 naive(``Z``) 的格式分叉。

- 输入解析 (``model_validate``) 不受影响，仍接受任意合法 datetime / 字符串。
- 非 datetime 字段原样输出，仅对 datetime 做归一。
- 子类若对某 datetime 字段定义了专属 ``field_serializer``，会覆盖本基类的通配逻辑。

设计依据见 [time.py](utils/time.py)「项目统一时区：采用北京时间」。
"""

from datetime import datetime

from pydantic import BaseModel, field_serializer

from backend.apps.common.utils.time import to_beijing


class BeijingTimeModel(BaseModel):
    """Response schema 基类：datetime 字段统一输出 aware 北京 ISO。"""

    @field_serializer("*")
    def _serialize_datetime_as_beijing(self, value):
        if isinstance(value, datetime):
            return to_beijing(value).isoformat()
        return value


__all__ = ["BeijingTimeModel"]
