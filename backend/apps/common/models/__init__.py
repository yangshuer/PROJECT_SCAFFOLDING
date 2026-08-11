# -*- coding: utf-8 -*-
# @文件说明: 共享数据库模型包

# 脚手架只保留声明式 Base；业务模型由各业务 app 自行定义（参考 apps/demo_app/models）。
from backend.apps.common.models.base import Base

__all__ = ["Base"]
