# -*- coding: utf-8 -*-
# @文件说明: SQLAlchemy 声明式 Base（业务模型入口）

# 脚手架全站模型统一挂这一个 DeclarativeBase（单 metadata），保证 Alembic
# 单迁移链 autogenerate 能发现全部表（task_records + 业务表）。
# 真正定义在 core/db_base.py（基础设施层），此处重导出供业务层按
# ``from backend.apps.common.models.base import Base`` 惯例引用。
from backend.core.db_base import Base

__all__ = ["Base"]
