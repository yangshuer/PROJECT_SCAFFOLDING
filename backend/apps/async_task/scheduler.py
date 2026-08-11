# -*- coding: utf-8 -*-
# @时间: 2026-03-26
# @开发者: yangshuer
# @文件说明: 任务调度器配置
"""
任务调度器配置

基于 TaskiqScheduler + ListRedisScheduleSource 实现定时任务调度。

特性:
- 支持静态定时任务 (通过 @broker.task(schedule=[...]) 定义)
- 支持动态调度 (运行时添加/取消定时任务)
- 支持 Cron 表达式、间隔时间、指定时间

启动调度器:
    taskiq scheduler backend.apps.async_task.scheduler:scheduler

使用示例:
    # 静态定时任务
    @broker.task(schedule=[{"cron": "0 2 * * *"}])  # 每天凌晨2点
    async def daily_cleanup():
        ...

    # 动态调度
    await my_task.schedule_by_time(
        schedule_source,
        now_beijing() + timedelta(hours=1),
    )
"""

from datetime import datetime, timedelta, timezone
from backend.apps.common.utils.time import now_beijing

from taskiq import TaskiqScheduler
from taskiq.abc.schedule_source import ScheduleSource
from taskiq.scheduler.scheduled_task import ScheduledTask
from taskiq_redis import ListRedisScheduleSource

from backend.apps.async_task.broker import broker, REDIS_URL
from backend.config import Config


# 调度源配置
# 配置项在 async_task.scheduler.key_prefix（dev/pro_config.yaml），键名与 yaml 对齐。
SCHEDULE_SOURCE_KEY_PREFIX = Config.async_task.get(
    "scheduler", {"key_prefix": "taskiq:schedule"}
).get("key_prefix", "taskiq:schedule") if hasattr(Config, 'async_task') else "taskiq:schedule"


# ================== 调度源 ==================

# Redis 调度源 (支持动态调度)
schedule_source = ListRedisScheduleSource(
    url=REDIS_URL,
    prefix=SCHEDULE_SOURCE_KEY_PREFIX,
)


class BrokerScheduleSource(ScheduleSource):
    """
    从 @broker.task(schedule=[...]) 装饰器读取静态调度。

    替代 --fs-discover，避免扫描 .venv 目录产生无效导入警告。
    在 startup() 时遍历 broker 的 local_task_registry，
    将带 schedule 参数的任务转换为 ScheduledTask。
    """

    def __init__(self):
        self._schedules: list[ScheduledTask] = []

    async def startup(self) -> None:
        for task in broker.local_task_registry.values():
            schedule_list = task.labels.get("schedule")
            if not schedule_list:
                continue
            for schedule_cfg in schedule_list:
                cron = schedule_cfg.get("cron")
                interval = schedule_cfg.get("interval")
                time = schedule_cfg.get("time")
                kwargs = {
                    "task_name": task.task_name,
                    "labels": {},
                    "args": [],
                    "kwargs": {},
                }
                if cron:
                    kwargs["cron"] = cron
                elif interval:
                    kwargs["interval"] = interval
                elif time:
                    kwargs["time"] = time
                else:
                    continue
                self._schedules.append(ScheduledTask(**kwargs))

    async def get_schedules(self) -> list[ScheduledTask]:
        return list(self._schedules)


# ================== 调度器 ==================

scheduler = TaskiqScheduler(
    broker=broker,
    sources=[schedule_source, BrokerScheduleSource()],
)


# ================== 动态调度工具函数 ==================

async def schedule_task_at(
    task_func,
    run_at: datetime,
    *args,
    **kwargs,
):
    """
    在指定时间执行任务

    Args:
        task_func: 任务函数 (被 @broker.task 装饰的函数)
        run_at: 执行时间 (UTC 时间)
        *args: 任务位置参数
        **kwargs: 任务关键字参数

    Returns:
        CreatedSchedule: 调度记录，可用于取消调度

    Example:
        from datetime import datetime, timedelta, timezone

        await schedule_task_at(
            send_email,
            now_beijing() + timedelta(hours=1),
            "user@example.com",
            "Subject",
            "Body",
        )
    """
    return await task_func.schedule_by_time(
        schedule_source,
        run_at,
        *args,
        **kwargs,
    )


async def schedule_task_cron(
    task_func,
    cron: str,
    *args,
    **kwargs,
):
    """
    按 Cron 表达式周期性执行任务

    Args:
        task_func: 任务函数
        cron: Cron 表达式 (如 "0 9 * * 1-5" 表示工作日早上9点)
        *args: 任务位置参数
        **kwargs: 任务关键字参数

    Returns:
        CreatedSchedule: 调度记录

    Example:
        # 每天早上9点执行
        await schedule_task_cron(daily_report, "0 9 * * *")

        # 每5分钟执行
        await schedule_task_cron(health_check, "*/5 * * * *")
    """
    return await task_func.schedule_by_cron(
        schedule_source,
        cron,
        *args,
        **kwargs,
    )


async def schedule_task_interval(
    task_func,
    interval: timedelta,
    *args,
    **kwargs,
):
    """
    按固定间隔执行任务

    Args:
        task_func: 任务函数
        interval: 执行间隔
        *args: 任务位置参数
        **kwargs: 任务关键字参数

    Returns:
        CreatedSchedule: 调度记录

    Example:
        # 每30分钟执行
        await schedule_task_interval(
            periodic_check,
            timedelta(minutes=30),
        )
    """
    return await task_func.schedule_by_interval(
        schedule_source,
        interval,
        *args,
        **kwargs,
    )


__all__ = [
    "scheduler",
    "schedule_source",
    "schedule_task_at",
    "schedule_task_cron",
    "schedule_task_interval",
]
