# 异步任务模块

基于 **Taskiq + RabbitMQ + Redis** 构建的生产级异步任务系统。

## 目录

- [架构概览](#架构概览)
- [快速开始](#快速开始)
- [任务类型](#任务类型)
  - [基本任务](#基本任务)
  - [带重试的任务](#带重试的任务)
  - [长时间运行任务](#长时间运行任务)
  - [批量任务](#批量任务)
- [多队列策略](#多队列策略)
- [定时任务](#定时任务)
  - [静态定时任务](#静态定时任务)
  - [动态调度](#动态调度)
  - [调度器启动](#调度器启动)
- [并发控制](#并发控制)
- [依赖注入](#依赖注入)
- [测试](#测试)
- [故障排查](#故障排查)

---

## 架构概览

```
┌─────────────────────────────────────────────────────────────────┐
│                         Producer (API)                           │
│                    发送任务到 RabbitMQ                           │
└─────────────────────────────────────────────────────────────────┘
                                │
                                ▼
┌─────────────────────────────────────────────────────────────────┐
│                        RabbitMQ Exchange                         │
│    ┌──────────┐    ┌──────────┐    ┌──────────┐                 │
│    │  email   │    │  report  │    │  default │                 │
│    │  Queue   │    │  Queue   │    │  Queue   │                 │
│    └──────────┘    └──────────┘    └──────────┘                 │
└─────────────────────────────────────────────────────────────────┘
        │                   │                   │
        ▼                   ▼                   ▼
┌──────────────┐    ┌──────────────┐    ┌──────────────┐
│Email Worker  │    │Report Worker │    │Default Worker│
│  (高并发)     │    │  (低并发)     │    │  (定时任务)   │
└──────────────┘    └──────────────┘    └──────────────┘
        │                   │                   │
        └───────────────────┼───────────────────┘
                            ▼
                   ┌─────────────────┐
                   │      Redis      │
                   │  - 结果存储      │
                   │  - 进度追踪      │
                   │  - 并发控制      │
                   │  - 调度存储      │
                   └─────────────────┘
```

### 目录结构

```
backend/apps/async_task/
├── __init__.py              # 模块入口
├── broker.py                # Broker 配置
├── limiter.py               # 分布式并发限制器
├── scheduler.py             # 调度器配置
├── dependencies/
│   └── redis.py             # Redis 依赖注入
├── decorators/
│   └── long_running.py      # TaskContext 进度追踪
└── tasks/
    ├── __init__.py
    ├── email.py             # 邮件任务
    ├── report.py            # 报表任务
    └── scheduled.py         # 定时任务
```

---

## 快速开始

### 1. 启动 Worker

```bash
cd backend

# 默认队列
./start_worker.sh broker

# Email 队列
./start_worker.sh email_broker

# Report 队列
./start_worker.sh report_broker
```

### 2. 发送任务

```python
import asyncio
from backend.apps.async_task import email_broker
from backend.apps.async_task.tasks.email import send_email

async def main():
    await email_broker.startup()

    # 发送任务
    task = await send_email.kiq(
        to="user@example.com",
        subject="欢迎",
        body="您好！",
    )
    print(f"任务ID: {task.task_id}")

    await email_broker.shutdown()

asyncio.run(main())
```

### 3. 等待结果

```python
# 阻塞等待结果
result = await task.wait_result(timeout=30)
if result and not result.error:
    print(f"结果: {result.return_value}")
else:
    print(f"失败: {result.error}")
```

---

## 任务类型

### 基本任务

最简单的任务定义：

```python
# backend/apps/async_task/tasks/my_task.py
from backend.apps.async_task import broker

@broker.task(task_name="my_task:hello")
async def hello(name: str) -> dict:
    """简单的异步任务"""
    return {"message": f"Hello, {name}!"}

# 调用
task = await hello.kiq("World")
result = await task.wait_result()
print(result.return_value)  # {"message": "Hello, World!"}
```

### 带重试的任务

对于可能失败的任务（如 API 调用），启用自动重试：

```python
@broker.task(
    task_name="api:call",
    retry_on_error=True,
    max_retries=3,  # 最多重试 3 次
)
async def call_external_api(url: str):
    """调用外部 API，失败自动重试"""
    async with httpx.AsyncClient() as client:
        response = await client.get(url)
        response.raise_for_status()
        return response.json()
```

**重试行为**：
- 失败后立即重试
- 重试 3 次后仍失败则标记任务失败
- 结果中包含最后一次错误信息

### 长时间运行任务

使用 `TaskContext` 追踪进度和阶段：

```python
from backend.apps.async_task import broker
from backend.apps.async_task.decorators import TaskContext
from taskiq import TaskiqDepends

@broker.task(task_name="report:generate")
async def generate_report(
    report_id: str,
    ctx: TaskContext = TaskiqDepends(),
):
    """
    生成报表任务（带进度追踪）
    """
    # 定义阶段
    ctx = TaskContext(
        task_id=report_id,
        redis=redis,  # Redis 连接
        stages=["数据下载", "数据解析", "报表生成", "结果通知"]
    )

    # 标记开始
    await ctx.mark_started()

    try:
        # 阶段1: 数据下载
        await ctx.next_stage()
        raw_data = await download_data()
        # 可选: 更新阶段内进度 (0.0 ~ 1.0)
        await ctx.update_stage_progress(0.5, "下载中...")

        # 阶段2: 数据解析
        await ctx.next_stage()
        parsed = await parse_data(raw_data)

        # 阶段3: 报表生成
        await ctx.next_stage()
        report = await create_report(parsed)

        # 阶段4: 结果通知
        await ctx.next_stage()
        await send_notification(report)

        # 完成
        await ctx.mark_completed(result="报表生成成功")
        return {"report_id": report_id, "status": "completed"}

    except Exception as e:
        await ctx.mark_failed(str(e))
        raise
```

**查询进度**：

```python
async def check_progress(report_id: str, redis):
    ctx = TaskContext(report_id, redis)
    progress = await ctx.get_progress()

    if progress:
        print(f"进度: {progress['progress'] * 100:.1f}%")
        print(f"状态: {progress['checkpoint'].get('status')}")
        print(f"阶段: {progress['checkpoint'].get('stage_name')}")
```

### 批量任务

处理批量数据，使用阶段内进度更新：

```python
@broker.task(task_name="batch:process")
async def batch_process_items(
    task_id: str,
    items: list[dict],
    redis,
):
    ctx = TaskContext(
        task_id=task_id,
        redis=redis,
        stages=["批量处理"]
    )

    await ctx.mark_started()
    await ctx.next_stage()

    total = len(items)
    results = []

    for i, item in enumerate(items):
        result = await process_item(item)
        results.append(result)

        # 更新阶段内进度
        progress = (i + 1) / total
        await ctx.update_stage_progress(progress, f"已处理 {i+1}/{total}")

    await ctx.mark_completed(result=f"处理了 {total} 个项目")
    return {"total": total, "results": results}
```

---

## 多队列策略

| Broker | 队列名 | 用途 | 并发建议 | Worker 数 |
|--------|--------|------|---------|-----------|
| `broker` | default | 普通任务、定时任务 | 100 | 2 |
| `email_broker` | email | 邮件发送 (快速) | 200 | 4 |
| `report_broker` | report | 报表生成 (长时间) | 5 | 2 |

### 使用不同队列

```python
# Email 队列 - 快速任务
from backend.apps.async_task import email_broker

@email_broker.task(task_name="email:send")
async def send_email(to: str, subject: str, body: str):
    ...

# Report 队列 - 长时间任务
from backend.apps.async_task import report_broker

@report_broker.task(task_name="report:generate")
async def generate_report(report_id: str):
    ...

# Default 队列 - 普通任务
from backend.apps.async_task import broker

@broker.task(task_name="notification:send")
async def send_notification(user_id: int, message: str):
    ...
```

### 启动命令

```bash
# 高并发 Email Worker
./start_worker.sh email_broker

# 低并发 Report Worker
./start_worker.sh report_broker

# 默认 Worker
./start_worker.sh broker
```

---

## 自定义扩展

### 自定义 Broker

当需要新的独立队列时，可以创建自定义 Broker。以新增 `notification_broker`（notification 队列）为例：

**步骤 1: 在 `broker.py` 中添加新 Broker**

```python
# backend/apps/async_task/broker.py

# ... 现有代码 ...

# ================== 新增: 通知队列 ==================
notification_broker = _create_broker(
    queue_name="notification",  # RabbitMQ 队列名
    qos=5,
)

# 注册生命周期事件
notification_broker.on_event(TaskiqEvents.WORKER_STARTUP)(_create_redis_pool)
notification_broker.on_event(TaskiqEvents.WORKER_SHUTDOWN)(_close_redis_pool)

__all__.append("notification_broker")
```

**步骤 2: 在 `__init__.py` 中导出**

```python
# backend/apps/async_task/__init__.py
from backend.apps.async_task.broker import (
    broker,
    email_broker,
    report_broker,
    notification_broker,  # 新增
    result_backend,
)

__all__ = [
    # ...
    "notification_broker",
]
```

**步骤 3: 创建任务模块**

```python
# backend/apps/async_task/tasks/notification.py
from backend.apps.async_task import notification_broker
from taskiq import TaskiqDepends
from backend.apps.async_task.limiter import ConcurrencyLimiter

@notification_broker.task(
    task_name="notification:send",
    retry_on_error=True,
    max_retries=2,
)
async def send_notification(
    recipient: str,
    content: str,
    # 限制通知任务全局最多 20 个并发
    _limiter: None = TaskiqDepends(ConcurrencyLimiter(limit=20)),
) -> dict:
    """发送通知"""
    # ... 业务实现 ...
    return {"sent": True, "recipient": recipient}
```

**步骤 4: 在 `tasks/__init__.py` 中导入**

```python
# backend/apps/async_task/tasks/__init__.py
from backend.apps.async_task.tasks import email, report, scheduled, notification  # 添加 notification
```

**步骤 5: 在启动脚本中注册**

在 `start_worker.sh` 的 `BROKER_TASKS` 追加 `notification_broker` 映射，并在 `ALL_BROKERS` 数组追加队列名，否则任务不会被 worker 消费。

### 自定义 Task 完整示例

下面是一个完整的自定义任务模块示例，包含多种任务类型：

```python
# backend/apps/async_task/tasks/notification.py
"""
通知任务模块

支持多种通知渠道:
- 邮件通知
- 短信通知
- 推送通知
- Webhook 回调
"""

import logging
from typing import Optional
from datetime import datetime

from taskiq import TaskiqDepends
from backend.apps.async_task import broker
from backend.apps.async_task.limiter import ConcurrencyLimiter
from backend.apps.async_task.decorators import TaskContext

logger = logging.getLogger(__name__)


# ================== 简单任务 ==================

@broker.task(task_name="notification:send_email")
async def send_notification_email(
    user_id: int,
    title: str,
    content: str,
) -> dict:
    """发送邮件通知"""
    # 获取用户邮箱
    user = await get_user_by_id(user_id)
    if not user or not user.email:
        return {"success": False, "error": "用户邮箱不存在"}

    # 发送邮件
    await send_email(
        to=user.email,
        subject=title,
        body=content,
    )

    return {"success": True, "email": user.email}


# ================== 带重试的任务 ==================

@broker.task(
    task_name="notification:webhook",
    retry_on_error=True,
    max_retries=3,
)
async def send_webhook(
    url: str,
    payload: dict,
    timeout: int = 30,
) -> dict:
    """发送 Webhook 回调（自动重试）"""
    import httpx

    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(url, json=payload)
        response.raise_for_status()

        return {
            "status_code": response.status_code,
            "response": response.text[:500],  # 截断
        }


# ================== 带并发限制的任务 ==================

@broker.task(task_name="notification:sms")
async def send_sms(
    phone: str,
    message: str,
    # 全局最多 10 个并发发送短信
    _limiter: None = TaskiqDepends(ConcurrencyLimiter(limit=10)),
) -> dict:
    """发送短信通知（限流）"""
    # 调用短信服务商 API
    result = await sms_provider.send(phone, message)

    return {
        "success": result.success,
        "message_id": result.message_id,
        "phone": phone,
    }


# ================== 长时间运行任务 ==================

@broker.task(task_name="notification:batch")
async def send_batch_notifications(
    task_id: str,
    notifications: list[dict],
    redis,
) -> dict:
    """批量发送通知（带进度追踪）"""

    # 创建上下文
    ctx = TaskContext(
        task_id=task_id,
        redis=redis,
        stages=["准备", "发送邮件", "发送短信", "发送推送", "完成"],
    )

    await ctx.mark_started()

    results = {"email": 0, "sms": 0, "push": 0, "failed": 0}

    # 阶段1: 准备
    await ctx.next_stage()
    await validate_notifications(notifications)

    # 阶段2: 发送邮件
    await ctx.next_stage()
    email_tasks = [n for n in notifications if n["type"] == "email"]
    for i, n in enumerate(email_tasks):
        try:
            await send_notification_email.kiq(n["user_id"], n["title"], n["content"])
            results["email"] += 1
        except Exception as e:
            results["failed"] += 1
            logger.error(f"Failed to send email: {e}")

        await ctx.update_stage_progress((i + 1) / len(email_tasks))

    # 阶段3: 发送短信
    await ctx.next_stage()
    sms_tasks = [n for n in notifications if n["type"] == "sms"]
    for i, n in enumerate(sms_tasks):
        try:
            await send_sms.kiq(n["phone"], n["message"])
            results["sms"] += 1
        except Exception:
            results["failed"] += 1

        await ctx.update_stage_progress((i + 1) / len(sms_tasks))

    # 阶段4: 发送推送
    await ctx.next_stage()
    push_tasks = [n for n in notifications if n["type"] == "push"]
    for i, n in enumerate(push_tasks):
        try:
            await send_push_notification(n["user_id"], n["title"], n["message"])
            results["push"] += 1
        except Exception:
            results["failed"] += 1

        await ctx.update_stage_progress((i + 1) / len(push_tasks))

    # 阶段5: 完成
    await ctx.next_stage()
    await ctx.mark_completed(result=str(results))

    return results


# ================== 任务链 ==================

@broker.task(task_name="notification:workflow")
async def notification_workflow(
    user_id: int,
    event_type: str,
) -> dict:
    """
    通知工作流 - 按顺序发送多种通知

    流程:
    1. 发送邮件
    2. 发送短信
    3. 发送推送
    4. 记录日志
    """
    # 1. 发送邮件
    email_task = await send_notification_email.kiq(
        user_id,
        f"事件通知: {event_type}",
        f"您有一个新的 {event_type} 事件",
    )

    # 2. 并行发送短信和推送
    user = await get_user_by_id(user_id)

    sms_task = await send_sms.kiq(
        user.phone,
        f"您有新的 {event_type} 事件",
    )

    push_task = await send_push_notification.kiq(
        user_id,
        "新事件",
        event_type,
    )

    # 3. 等待所有任务完成
    await email_task.wait_result()
    await sms_task.wait_result()
    await push_task.wait_result()

    # 4. 记录日志
    await log_notification(user_id, event_type)

    return {"success": True, "user_id": user_id, "event_type": event_type}


__all__ = [
    "send_notification_email",
    "send_webhook",
    "send_sms",
    "send_batch_notifications",
    "notification_workflow",
]
```

### 自定义定时任务示例

**场景: 数据同步任务**

```python
# backend/apps/async_task/tasks/sync.py
"""
数据同步定时任务模块

支持:
- 静态定时同步 (通过 cron 表达式)
- 动态触发同步
- 增量同步
- 全量同步
"""

import logging
from datetime import datetime, timezone
from typing import Optional

from backend.apps.async_task import broker
from backend.apps.async_task.decorators import TaskContext
from backend.apps.async_task.limiter import ConcurrencyLimiter
from taskiq import TaskiqDepends

logger = logging.getLogger(__name__)


# ================== 静态定时同步任务 ==================

@broker.task(
    task_name="sync:hourly",
    schedule=[{"cron": "0 * * * *"}],  # 每小时整点
)
async def hourly_sync():
    """
    每小时增量同步

    同步最近 1 小时变更的数据
    """
    logger.info("Starting hourly sync...")

    # 获取最后同步时间
    last_sync = await get_last_sync_time("hourly")

    # 增量同步
    changes = await fetch_incremental_changes(last_sync)

    if changes:
        await apply_changes(changes)
        await update_last_sync_time("hourly", datetime.now(timezone.utc))

    logger.info(f"Hourly sync completed: {len(changes)} changes")

    return {
        "sync_type": "hourly",
        "changes": len(changes),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@broker.task(
    task_name="sync:daily_full",
    schedule=[{"cron": "30 2 * * *"}],  # 每天凌晨 2:30
)
async def daily_full_sync():
    """
    每日全量同步

    执行全量数据校验和同步
    """
    logger.info("Starting daily full sync...")

    # 全量同步（可能需要较长时间）
    all_data = await fetch_all_data()
    await sync_all_data(all_data)
    await verify_data_integrity()

    logger.info("Daily full sync completed")

    return {
        "sync_type": "daily_full",
        "total_records": len(all_data),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


# ================== 业务定时任务 ==================

@broker.task(
    task_name="sync:user_stats",
    schedule=[{"cron": "*/10 * * * *"}],  # 每 10 分钟
)
async def sync_user_statistics():
    """
    用户统计同步

    定期计算并同步用户统计数据
    """
    # 计算统计数据
    stats = await calculate_user_stats()

    # 同步到数据仓库
    await sync_to_warehouse("user_stats", stats)

    return {"updated": len(stats)}


@broker.task(
    task_name="sync:cleanup",
    schedule=[{"cron": "0 4 * * 0"}],  # 每周日凌晨 4:00
)
async def weekly_cleanup():
    """
    每周清理任务

    清理过期数据、归档历史记录
    """
    # 清理 30 天前的数据
    deleted = await cleanup_old_data(days=30)

    # 归档到冷存储
    archived = await archive_to_cold_storage()

    return {
        "deleted": deleted,
        "archived": archived,
    }


# ================== 带进度的同步任务 ==================

@broker.task(
    task_name="sync:custom",
    retry_on_error=True,
    max_retries=2,
)
async def custom_sync(
    task_id: str,
    source: str,
    target: str,
    options: dict,
    redis,
    # 限制并发
    _limiter: None = TaskiqDepends(ConcurrencyLimiter(limit=3)),
) -> dict:
    """
    自定义同步任务（带进度追踪）

    Args:
        task_id: 任务 ID
        source: 数据源
        target: 目标
        options: 同步选项
        redis: Redis 连接
    """
    ctx = TaskContext(
        task_id=task_id,
        redis=redis,
        stages=["连接数据源", "读取数据", "转换数据", "写入目标", "验证"],
    )

    await ctx.mark_started()

    # 阶段1: 连接数据源
    await ctx.next_stage()
    source_conn = await connect_source(source)

    # 阶段2: 读取数据
    await ctx.next_stage()
    data = await read_data(source_conn, options)
    total = len(data)

    # 阶段3: 转换数据
    await ctx.next_stage()
    transformed = []
    for i, item in enumerate(data):
        transformed.append(await transform_item(item))
        await ctx.update_stage_progress((i + 1) / total, f"转换 {i+1}/{total}")

    # 阶段4: 写入目标
    await ctx.next_stage()
    target_conn = await connect_target(target)
    for i, item in enumerate(transformed):
        await write_item(target_conn, item)
        await ctx.update_stage_progress((i + 1) / total, f"写入 {i+1}/{total}")

    # 阶段5: 验证
    await ctx.next_stage()
    await verify_sync(source_conn, target_conn)

    await ctx.mark_completed(result=f"同步了 {total} 条记录")

    return {
        "source": source,
        "target": target,
        "total": total,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


__all__ = [
    "hourly_sync",
    "daily_full_sync",
    "sync_user_statistics",
    "weekly_cleanup",
    "custom_sync",
]
```

**使用动态调度触发自定义同步**:

```python
from datetime import datetime, timedelta, timezone
from backend.apps.async_task.scheduler import schedule_task_at, schedule_task_cron
from backend.apps.async_task.tasks.sync import custom_sync

# 1. 立即执行一次性同步
task = await custom_sync.kiq(
    task_id="sync_001",
    source="database_a",
    target="database_b",
    options={"incremental": True},
    redis=redis_client,
)

# 2. 1小时后执行同步
await schedule_task_at(
    custom_sync,
    datetime.now(timezone.utc) + timedelta(hours=1),
    task_id="sync_002",
    source="api_endpoint",
    target="data_warehouse",
    options={"full": True},
    redis=redis_client,
)

# 3. 设置周期性同步 (每小时)
await schedule_task_cron(
    custom_sync,
    "0 * * * *",
    task_id="periodic_sync",
    source="external_api",
    target="local_db",
    options={"incremental": True},
    redis=redis_client,
)
```

---

## 定时任务

### 静态定时任务

使用 `schedule` 参数定义静态定时任务：

```python
# backend/apps/async_task/tasks/scheduled.py
from backend.apps.async_task import broker

@broker.task(
    task_name="scheduled:health_check",
    schedule=[{"cron": "*/30 * * * *"}],  # 每 30 分钟
)
async def health_check():
    """健康检查"""
    return {
        "redis": await check_redis(),
        "rabbitmq": await check_rabbitmq(),
        "database": await check_database(),
    }
```

**Cron 表达式说明**：

```
┌───────────── 分钟 (0 - 59)
│ ┌───────────── 小时 (0 - 23)
│ │ ┌───────────── 日 (1 - 31)
│ │ │ ┌───────────── 月 (1 - 12)
│ │ │ │ ┌───────────── 星期 (0 - 6, 0=周日)
│ │ │ │ │
* * * * *

示例:
"0 3 * * *"     → 每天凌晨 3:00
"*/5 * * * *"   → 每 5 分钟
"0 8 * * 1-5"   → 工作日早上 8:00
"0 2 * * 0"     → 每周日凌晨 2:00
"0 0 1 * *"     → 每月 1 号凌晨
```

### 动态调度

运行时添加/取消定时任务：

```python
from datetime import datetime, timedelta, timezone
from backend.apps.async_task.scheduler import (
    schedule_task_at,
    schedule_task_cron,
    schedule_task_interval,
)
from backend.apps.async_task.tasks.email import send_email

# 1. 指定时间执行 (一次性)
run_at = datetime.now(timezone.utc) + timedelta(hours=1)
await schedule_task_at(
    send_email,
    run_at,
    "user@example.com",
    "定时邮件",
    "这是一封定时发送的邮件",
)

# 2. Cron 表达式 (周期性)
await schedule_task_cron(
    send_email,
    "0 9 * * 1-5",  # 工作日早上 9 点
    "user@example.com",
    "每日提醒",
    "这是您的每日提醒邮件",
)

# 3. 固定间隔 (周期性)
await schedule_task_interval(
    send_email,
    timedelta(minutes=30),  # 每 30 分钟
    "user@example.com",
    "周期通知",
    "这是一个周期性通知",
)
```

### 调度器启动

```bash
# 启动调度器
./start_scheduler.sh
```

**启动脚本内容**：

```bash
#!/bin/bash
cd "$(dirname "$0")/.."

echo "Starting taskiq scheduler..."

taskiq scheduler backend.apps.async_task.scheduler:scheduler \
    backend.apps.async_task.tasks.scheduled \
    backend.apps.async_task.tasks.email \
    backend.apps.async_task.tasks.report
```

**生产环境**：

```bash
# 使用 systemd 或 supervisor 管理调度器
# 确保 Worker 和 Scheduler 同时运行
```

---

## 并发控制

### 分布式并发限制器

使用 Redis 限制跨所有 Worker 的全局并发：

```python
from taskiq import TaskiqDepends
from backend.apps.async_task import report_broker
from backend.apps.async_task.limiter import ConcurrencyLimiter

@report_broker.task(task_name="report:heavy")
async def generate_heavy_report(
    report_id: str,
    # 全局最多 3 个并发执行此任务
    _limiter: None = TaskiqDepends(ConcurrencyLimiter(limit=3)),
):
    """生成大型报表（限制并发）"""
    await do_heavy_work()
```

**工作原理**：
1. 使用 Redis 键作为原子计数器
2. 任务开始前检查当前并发数
3. 达到限制时自动 requeue（不丢失任务）
4. 任务完成后减少计数器

### 多任务共享限制

```python
# 两个任务共享同一个并发限制
@broker.task(task_name="task:a")
async def task_a(
    _limiter: None = TaskiqDepends(
        ConcurrencyLimiter(limit=5, counter_name="shared_limit")
    ),
):
    ...

@broker.task(task_name="task:b")
async def task_b(
    _limiter: None = TaskiqDepends(
        ConcurrencyLimiter(limit=5, counter_name="shared_limit")
    ),
):
    ...
# task_a 和 task_b 加起来最多 5 个并发
```

### 带 TTL 的限制器

防止 Worker 崩溃导致计数器泄漏：

```python
from backend.apps.async_task.limiter import ConcurrencyLimiterWithTTL

@broker.task(task_name="task:with_ttl")
async def task_with_ttl(
    _limiter: None = TaskiqDepends(
        ConcurrencyLimiterWithTTL(limit=10, lock_ttl=3600)  # 1小时过期
    ),
):
    ...
```

---

## 依赖注入

### Redis 连接

```python
from taskiq import TaskiqDepends
from redis.asyncio import Redis
from backend.apps.async_task.dependencies.redis import get_redis_connection

@broker.task
async def cache_data(
    key: str,
    value: str,
    redis: Redis = TaskiqDepends(get_redis_connection),
):
    """使用 Redis 连接"""
    await redis.set(key, value, ex=3600)
```

### 自定义依赖

```python
from taskiq import TaskiqDepends, Context, TaskiqState

# 1. 数据库连接
async def get_db(state: TaskiqState):
    """获取数据库连接"""
    from sqlalchemy.ext.asyncio import AsyncSession
    async with AsyncSession(state.db_engine) as session:
        yield session

@broker.task
async def query_data(
    user_id: int,
    db = TaskiqDepends(get_db),
):
    result = await db.execute(select(User).where(User.id == user_id))
    return result.scalar()

# 2. 配置注入
async def get_config(state: TaskiqState):
    """获取配置"""
    return state.config

@broker.task
async def send_with_config(
    message: str,
    config = TaskiqDepends(get_config),
):
    api_key = config.api_key
    ...
```

---

## 测试

### 运行测试脚本

```bash
cd backend

# 1. 确保 Worker 运行
./start_worker.sh broker

# 2. 运行测试（脚手架自带测试：认证 / 服务层 DB / 冒烟）
pytest                            # 全量（无需起中间件，DB 测试用内存 SQLite）
```

### 手动测试

```python
import asyncio
from backend.apps.async_task import broker
from backend.apps.async_task.tasks.email import send_email

async def main():
    await broker.startup()

    # 发送测试邮件
    task = await send_email.kiq(
        to="test@example.com",
        subject="测试邮件",
        body="这是一封测试邮件",
    )

    print(f"任务ID: {task.task_id}")

    # 等待结果
    result = await task.wait_result(timeout=30)
    if result and not result.error:
        print(f"发送成功: {result.return_value}")
    else:
        print(f"发送失败: {result.error if result else '超时'}")

    await broker.shutdown()

asyncio.run(main())
```

---

## 故障排查

### Worker 无法启动

```bash
# 检查 RabbitMQ 连接
python -c "
import aio_pika, asyncio
async def test():
    conn = await aio_pika.connect_robust('amqp://admin:admin123@host:5672')
    await conn.close()
    print('RabbitMQ 连接正常')
asyncio.run(test())
"

# 检查 Redis 连接
python -c "
import redis.asyncio as redis, asyncio
async def test():
    r = redis.from_url('redis://:password@host:6379/0')
    await r.ping()
    await r.aclose()
    print('Redis 连接正常')
asyncio.run(test())
"
```

### 任务不被执行

| 检查项 | 解决方案 |
|--------|----------|
| Worker 未运行 | 启动 Worker: `./start_worker.sh broker` |
| 任务未发送 | 检查发送脚本是否有 `任务已发送` 输出 |
| 队列不匹配 | 确保任务的 broker 和 Worker 的 broker 一致 |
| 任务未导入 | 检查 `__init__.py` 中的导入 |

### 常见错误

| 错误 | 原因 | 解决 |
|------|------|------|
| `task "xxx" is not found` | Worker 未导入任务模块 | 检查 `tasks/__init__.py` 导入 |
| `No startup error` | 发送任务前未调用 `startup()` | 添加 `await broker.startup()` |
| `Cannot get result` | 结果已过期或 Worker 未启动 | 检查 Redis 和 Worker 状态 |
| `Task timeout` | 任务执行时间过长 | 增加 timeout 或优化任务 |

### 日志级别

```bash
# 调试模式启动 Worker
taskiq worker backend.apps.async_task:broker --log-level DEBUG
```

---

## 配置文件

配置位于 `backend/config/{env}_config.yaml`:

```yaml
# Redis
redis:
  url: "redis://:password@host:port/0"

# RabbitMQ
rabbitmq: "amqp://user:password@host:port"

# 异步任务 (可选)
async_task:
  result_expire_time: 1800  # 结果过期时间 (秒), 默认 30 分钟
  scheduler:
    key_prefix: "taskiq:schedule"  # 调度存储前缀
```

---

## 参考文档

- [Taskiq 官方文档](https://taskiq-python.github.io/)
- [taskiq-aio-pika](https://github.com/taskiq-python/taskiq-aio-pika)
- [taskiq-redis](https://github.com/taskiq-python/taskiq-redis)
- [RabbitMQ 文档](https://www.rabbitmq.com/docs)
- [Redis 文档](https://redis.io/docs)
