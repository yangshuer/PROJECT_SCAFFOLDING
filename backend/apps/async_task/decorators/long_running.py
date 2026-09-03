# -*- coding: utf-8 -*-
# @时间: 2026-03-27
# @开发者: yangshuer
# @文件说明: 长时间运行任务工具类
"""
长时间运行任务工具类

提供 TaskContext 类，用于进度追踪和阶段管理。
"""

import asyncio
import functools
import json
import logging
import time
from datetime import datetime
from backend.apps.common.utils.time import now_beijing
from typing import Callable, Optional, List, Any

logger = logging.getLogger("async_task")


class TaskContext:
    """
    任务上下文

    封装进度追踪和阶段管理，提供简洁的 API。

    Attributes:
        task_id: 任务唯一标识
        current_stage: 当前阶段索引
        total_stages: 总阶段数
        stages: 阶段名称列表

    使用示例:
        ```python
        # ================== 基础用法 ==================

        async def process_data_task(task_id: str, redis, data):
            # 1. 创建上下文，定义任务阶段
            ctx = TaskContext(
                task_id=task_id,
                redis=redis,
                stages=["数据下载", "数据解析", "数据存储", "结果通知"]
            )

            # 2. 标记任务开始
            await ctx.mark_started()

            try:
                # 3. 阶段1: 数据下载
                await ctx.next_stage()  # 自动进入下一阶段
                raw_data = await download_data(data.url)
                # 可选: 更新阶段内进度 (0.0 ~ 1.0)
                await ctx.update_stage_progress(0.5, "下载中...")

                # 4. 阶段2: 数据解析
                await ctx.next_stage()
                parsed = await parse_data(raw_data)

                # 5. 阶段3: 数据存储
                await ctx.next_stage()
                await save_to_db(parsed)

                # 6. 阶段4: 结果通知
                await ctx.next_stage()
                await send_notification(data.user_id)

                # 7. 标记任务完成
                await ctx.mark_completed(result="处理成功")

            except Exception as e:
                # 8. 标记任务失败
                await ctx.mark_failed(str(e))
                raise


        # ================== 手动设置进度 ==================

        async def simple_task(task_id: str, redis):
            ctx = TaskContext(task_id, redis)

            await ctx.mark_started()

            # 手动设置进度 (0.0 ~ 1.0)
            await ctx.set_progress(0.3, {"step": "初始化"})

            # ... 执行任务 ...

            await ctx.set_progress(0.6, {"step": "处理中"})

            # ... 执行任务 ...

            await ctx.mark_completed()


        # ================== 获取进度 (用于监控) ==================

        async def check_task_progress(task_id: str, redis):
            ctx = TaskContext(task_id, redis)

            progress_info = await ctx.get_progress()
            if progress_info:
                print(f"进度: {progress_info['progress'] * 100:.1f}%")
                print(f"状态: {progress_info['checkpoint'].get('status')}")
                print(f"阶段: {progress_info['checkpoint'].get('stage_name')}")

            return progress_info


        # ================== 阶段内多步骤 ==================

        async def batch_process_task(task_id: str, redis, items):
            ctx = TaskContext(
                task_id=task_id,
                redis=redis,
                stages=["批量处理"]
            )

            await ctx.mark_started()
            await ctx.next_stage()

            total = len(items)
            for i, item in enumerate(items):
                await process_item(item)
                # 更新阶段内进度
                progress = (i + 1) / total
                await ctx.update_stage_progress(progress, f"已处理 {i+1}/{total}")

            await ctx.mark_completed()
        ```

    进度存储结构 (Redis):
        Key: task:{task_id}:progress
        Fields:
            - progress: 进度值 (0.0 ~ 1.0, -1 表示失败)
            - checkpoint: 检查点数据 (JSON 字符串)
            - last_seen: 最后更新时间戳
            - updated_at: ISO 格式更新时间
        TTL: 24 小时

    """

    def __init__(
        self,
        task_id: str,
        redis,
        stages: Optional[List[str]] = None,
    ):
        self.task_id = task_id
        self._redis = redis
        self._key = f"task:{task_id}:progress"

        self.stages = stages or []
        self.total_stages = len(self.stages)
        self.current_stage = -1  # -1 表示未开始
        self._start_time = time.time()
        self._extra_data: dict = {}

    # ================== 进度操作 ==================

    async def set_progress(self, progress: float, checkpoint: Optional[dict] = None):
        """
        设置进度 (0.0 ~ 1.0)

        Args:
            progress: 进度值 (0.0 ~ 1.0)
            checkpoint: 检查点数据 (用于断点续传)
        """
        data = {
            "progress": progress,
            # JSON 序列化：get_progress 按JSON 解析。历史上用 str()/eval() 往返，
            # eval 会执行任意字面量——任何能写这把 Redis key 的主体都能注入代码
            "checkpoint": json.dumps(checkpoint or {}, default=str, ensure_ascii=False),
            "last_seen": time.time(),
            "updated_at": now_beijing().isoformat(),
        }
        await self._redis.hset(self._key, mapping={k: str(v) for k, v in data.items()})
        await self._redis.expire(self._key, 86400)  # 24小时过期

    async def get_progress(self) -> Optional[dict]:
        """获取当前进度"""
        data = await self._redis.hgetall(self._key)
        if not data:
            return None

        # 处理 bytes 类型 (Redis 返回的 key/value 可能是 bytes)
        def decode(val):
            if isinstance(val, bytes):
                return val.decode("utf-8")
            return val

        decoded = {decode(k): decode(v) for k, v in data.items()}
        raw_checkpoint = decoded.get("checkpoint", "{}")
        try:
            checkpoint = json.loads(raw_checkpoint) if isinstance(raw_checkpoint, str) else (raw_checkpoint or {})
        except ValueError:
            logger.warning(f"Task {self.task_id} checkpoint 无法按 JSON 解析，已忽略: {str(raw_checkpoint)[:100]}")
            checkpoint = {}
        return {
            "progress": float(decoded.get("progress", 0)),
            "checkpoint": checkpoint,
            "last_seen": float(decoded.get("last_seen", 0)),
            "updated_at": decoded.get("updated_at"),
        }

    # ================== 生命周期 ==================

    async def mark_started(self):
        """标记任务开始"""
        logger.info(f"Task {self.task_id} started")
        await self.set_progress(0.0, {"status": "started", "stages": self.stages})

    async def mark_completed(self, result: Any = None):
        """标记任务完成"""
        logger.info(f"Task {self.task_id} completed")
        checkpoint = {"status": "completed"}
        if result:
            checkpoint["result"] = str(result)[:500]  # 截断防止过长
        await self.set_progress(1.0, checkpoint)

    async def mark_failed(self, error: str):
        """标记任务失败"""
        logger.error(f"Task {self.task_id} failed: {error}")
        await self.set_progress(-1, {"status": "failed", "error": error})

    # ================== 阶段管理 ==================

    async def next_stage(self, stage_name: Optional[str] = None):
        """
        推进到下一阶段

        自动计算进度百分比并更新状态。

        Args:
            stage_name: 阶段名称 (可选，如果不提供则使用 stages 中的名称)
        """
        self.current_stage += 1

        if self.total_stages > 0:
            progress = (self.current_stage + 1) / self.total_stages
        else:
            progress = 1.0

        current_name = stage_name or (
            self.stages[self.current_stage] if self.current_stage < self.total_stages else "unknown"
        )

        checkpoint = {
            "status": "running",
            "stage": self.current_stage,
            "stage_name": current_name,
            "stages": self.stages,
        }
        await self.set_progress(progress, checkpoint)
        logger.info(
            f"Task {self.task_id} entered stage {self.current_stage + 1}: {current_name} ({progress*100:.1f}%)"
        )
    async def update_stage_progress(self, progress_within_stage: float, message: Optional[str] = None):
        """
        更新当前阶段内的进度

        用于阶段内有多个步骤的情况。
        """
        if self.current_stage < 0:
            return

        if self.total_stages > 0:
            stage_weight = 1.0 / self.total_stages
            base_progress = self.current_stage * stage_weight
            progress = base_progress + progress_within_stage * stage_weight
        else:
            progress = progress_within_stage
        checkpoint = {
            "status": "running",
            "stage": self.current_stage,
            "stage_name": self.stages[self.current_stage] if self.current_stage < self.total_stages else "unknown",
            "message": message,
        }
        await self.set_progress(progress, checkpoint)

    # ================== 辅助方法 ==================

    def set_extra(self, key: str, value: Any):
        """设置额外数据 (会附加到所有 checkpoint)"""
        self._extra_data[key] = value

    def get_elapsed_time(self) -> float:
        """获取已运行时间 (秒)"""
        return time.time() - self._start_time


__all__ = [
    "TaskContext",
]
