# -*- coding: utf-8 -*-
# @时间: 2026-03-26
# @开发者: yangshuer
# @文件说明: 报表生成任务
"""
报表生成任务模块

定义报表相关的长时间运行任务，使用 report_broker (report 队列)。
这些任务通常需要数分钟到数小时完成，因此:
- 不设置超时限制
- 使用 TaskContext 记录执行进度
- 使用低并发限制

使用示例:
    from backend.apps.async_task.tasks.report import generate_report

    # 提交报表生成任务
    task = await generate_report.kiq(
        report_id="report_001",
        report_type="daily_summary",
    )

    # 查询进度 (使用 Task ID)
    from redis.asyncio import Redis
    from backend.apps.async_task.broker import REDIS_URL
    from backend.apps.async_task.decorators import TaskContext

    async with Redis.from_url(REDIS_URL) as redis:
        ctx = TaskContext(task.task_id, redis)
        progress = await ctx.get_progress()
        print(f"进度: {progress['progress'] * 100:.0f}%")
        print(f"阶段: {progress['checkpoint'].get('stage_name')}")
"""

import asyncio
import logging
from typing import Optional

from backend.apps.async_task import report_broker as broker
from backend.apps.async_task.limiter import ConcurrencyLimiter
from backend.apps.async_task.dependencies.redis import get_redis
from backend.apps.async_task.decorators import TaskContext

from taskiq import TaskiqDepends, Context

logger = logging.getLogger(__name__)


# ================== 报表生成任务 ==================

STAGES = ["数据收集", "数据处理", "生成报表"]


@broker.task(
    task_name="report:generate",
    # 不设置 timeout，允许长时间运行
)
async def generate_report(
    report_id: str,
    report_type: str,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    # 依赖注入
    _context: Context = TaskiqDepends(),
    _redis = TaskiqDepends(get_redis),
    _limiter: None = TaskiqDepends(ConcurrencyLimiter(limit=5)),
) -> dict:
    """
    生成报表

    这是一个长时间运行的任务示例，支持:
    - 进度追踪 (使用 TaskContext)
    - 阶段管理
    - 无超时限制

    Args:
        report_id: 报表唯一标识
        report_type: 报表类型 (如 daily_summary / user_activity 等，按业务定义)
        date_from: 开始日期 (YYYY-MM-DD)
        date_to: 结束日期 (YYYY-MM-DD)

    Returns:
        {"success": True, "url": "报表下载链接"}
    """
    task_id = _context.message.task_id

    # 使用 TaskContext 进行进度追踪
    ctx = TaskContext(
        task_id=task_id,
        redis=_redis,
        stages=STAGES,
    )

    logger.info(
        f"Starting report generation: {report_id} ({report_type}) - Task ID: {task_id}"
    )

    # 标记开始
    await ctx.mark_started()

    try:
        # 阶段 1: 数据收集
        await ctx.next_stage()
        data = await _collect_report_data(report_type, date_from, date_to)
        await ctx.update_stage_progress(1.0, "数据收集完成")
        logger.info(f"Data collected for {report_id}")

        # 阶段 2: 数据处理
        await ctx.next_stage()
        processed = await _process_data(data)
        await ctx.update_stage_progress(1.0, "数据处理完成")
        logger.info(f"Data processed for {report_id}")

        # 阶段 3: 生成报表
        await ctx.next_stage()
        report_url = await _generate_report_file(report_id, processed)
        logger.info(f"Report generated: {report_url}")

        # 完成
        await ctx.mark_completed(result=report_url)

        return {
            "success": True,
            "report_id": report_id,
            "url": report_url,
            "elapsed_time": ctx.get_elapsed_time(),
        }

    except Exception as e:
        await ctx.mark_failed(str(e))
        raise


# ================== 内部实现函数 ==================


async def _collect_report_data(report_type: str, date_from: str, date_to: str) -> dict:
    """
    收集报表数据

    根据报表类型从数据源查询原始数据。

    业务逻辑补充位置:
    --------------------
    1. 根据 report_type 选择不同的数据查询逻辑:

       if report_type == "daily_summary":
           # 每日汇总 - 查询业务明细数据
           # 示例:
           # from backend.apps.xxx.models import XxxRecord
           # records = await XxxRecord.filter(
           #     created_at__gte=date_from,
           #     created_at__lte=date_to
           # ).all()
           # return {"records": [record.to_dict() for record in records]}

    2. 数据量较大时考虑分批查询

    3. 可以调用外部 API 获取补充数据
    --------------------
    """
    # === 以下是模拟逻辑，实际业务实现后删除 ===
    await asyncio.sleep(5)  # 模拟数据收集耗时
    return {
        "data": "sample",
        "report_type": report_type,
        "date_range": f"{date_from}~{date_to}",
    }


async def _process_data(data: dict) -> dict:
    """
    处理数据

    对原始数据进行聚合、计算、格式化等处理。

    业务逻辑补充位置:
    --------------------
    1. 数据聚合:
       - 按时间维度聚合 (日/周/月)
       - 按分类维度聚合 (如状态/来源/自定义分组)

    2. 统计计算:
       - 总计/平均值/最大值/最小值
       - 同比/环比增长率
       - 百分比占比

    3. 数据清洗和格式转换
    --------------------
    """
    # === 以下是模拟逻辑，实际业务实现后删除 ===
    await asyncio.sleep(3)  # 模拟数据处理耗时
    return {
        "processed": True,
        "raw_data": data,
        "summary": {
            "total_count": 100,
            "avg_value": 3.5,
        },
    }


async def _generate_report_file(report_id: str, data: dict) -> str:
    """
    生成报表文件

    将处理后的数据生成为可下载的文件 (PDF/Excel/CSV)。

    业务逻辑补充位置:
    --------------------
    1. 选择文件格式:
       - PDF: reportlab, weasyprint
       - Excel: openpyxl, xlsxwriter
       - CSV: Python 内置 csv 模块

    2. 文件存储:
       - 本地存储
       - 对象存储 (MinIO/OSS/S3)
    --------------------
    """
    # === 以下是模拟逻辑，实际业务实现后删除 ===
    await asyncio.sleep(2)  # 模拟文件生成耗时
    return f"https://storage.example.com/reports/{report_id}.pdf"


__all__ = [
    "generate_report",
    "STAGES",
]
