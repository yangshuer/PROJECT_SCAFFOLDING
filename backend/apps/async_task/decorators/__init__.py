# -*- coding: utf-8 -*-
# @时间: 2026-03-27
# @开发者: yangshuer
# @文件说明: 装饰器模块

"""
装饰器模块

提供长时间运行任务的装饰器和工具。
"""

from backend.apps.async_task.decorators.long_running import TaskContext

__all__ = [
    "TaskContext",
]
