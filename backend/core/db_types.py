# -*- coding: utf-8 -*-
# @文件说明: 跨方言 SQLAlchemy 类型工具 (共享类型)

import uuid

from sqlalchemy import Column, String, JSON, TypeDecorator

# PostgreSQL 方言兼容
try:
    from sqlalchemy.dialects.postgresql import UUID as PG_UUID, JSONB as PG_JSONB
except ImportError:
    PG_UUID = None
    PG_JSONB = None


class _JSONBType(TypeDecorator):
    """跨方言 JSON: PostgreSQL → JSONB, 其他 → JSON"""
    impl = JSON
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql" and PG_JSONB is not None:
            return dialect.type_descriptor(PG_JSONB())
        return dialect.type_descriptor(JSON())


class _UUIDType(TypeDecorator):
    """跨方言 UUID: PostgreSQL → UUID, 其他 → CHAR(36)"""
    impl = String(36)
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql" and PG_UUID is not None:
            return dialect.type_descriptor(PG_UUID(as_uuid=True))
        return dialect.type_descriptor(String(36))

    def bind_processor(self, dialect):
        # PostgreSQL 的 UUID 类型原生接受 uuid.UUID 对象（asyncpg 直接写），
        # 无需转换；其他方言（如 SQLite 测试）列是 CHAR(36)，必须把 UUID → str，
        # 否则模型 default=uuid.uuid4 产出的 UUID 对象在 SQLite 上 bind 报
        # "type 'UUID' is not supported"。这样测试无需在业务代码里显式传 str(uuid)。
        if dialect.name == "postgresql":
            return None
        def process(value):
            if value is None:
                return None
            return str(value) if isinstance(value, uuid.UUID) else value
        return process


def _uuid_col(*args, **kwargs):
    return Column(_UUIDType(), *args, **kwargs)


def _json_col(*args, name=None, **kwargs):
    if name:
        return Column(name, _JSONBType(), *args, **kwargs)
    return Column(_JSONBType(), *args, **kwargs)
