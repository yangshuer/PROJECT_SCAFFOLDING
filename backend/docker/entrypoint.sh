#!/bin/bash
# ============================================================
# Scaffold Docker 统一入口 — 按 $SVC 分发到不同进程
#
# 用法:
#   Sanic 服务:      SVC=gateway    (或 demo_app)
#   Taskiq Worker:   SVC=broker     (或 email_broker/report_broker)
#   Taskiq Scheduler: SVC=scheduler
#   Alembic 迁移:    SVC=migrate
# ============================================================
set -euo pipefail

SVC="${SVC:-}"
if [ -z "$SVC" ]; then
    echo "❌ 环境变量 SVC 未设置。请指定: gateway|demo_app|broker|email_broker|report_broker|scheduler|migrate"
    exit 1
fi

echo "🚀 Scaffold entrypoint: SVC=$SVC  SERVER_START_MODE=${SERVER_START_MODE:-pro}"

# ============================================================
# 等待 Nacos 就绪（仅 Sanic 服务需要）
#
# 宿主机重启后，Docker 的 restart 策略自动拉起容器时【不评估 depends_on 健康条件】，
# app 可能抢在 Nacos（JVM 慢启动）前启动 → 首次注册失败。这里软等待缩小
# 「未注册、网关 502」窗口。失败/超时也【绝不阻塞】启动——进程内 ensure_registered
# 会持续重试补注册（真正的兜底）。
# ============================================================
wait_for_nacos() {
    local addr="${PRO_NACOS_HTTP_SERVER:-${DEV_NACOS_HTTP_SERVER:-nacos:8848}}"
    echo "⏳ 等待 Nacos 就绪: $addr (最多 ~90s，失败不阻塞)"
    python - "$addr" <<'PY' || echo "⚠️  Nacos 就绪检查未通过，继续启动（依赖进程内注册自愈）"
import sys, time, urllib.request
addr = sys.argv[1]
url = f"http://{addr}/nacos/v1/console/health/readiness"
deadline = time.time() + 90
last = None
while time.time() < deadline:
    try:
        with urllib.request.urlopen(url, timeout=3) as r:
            if r.status == 200:
                print("✅ Nacos 就绪")
                sys.exit(0)
            last = f"HTTP {r.status}"
    except Exception as e:
        last = f"{type(e).__name__}: {e}"
    time.sleep(2)
print(f"⚠️  Nacos 未就绪（最近: {last}），继续启动")
sys.exit(1)
PY
}

# ============================================================
# 1. Sanic 微服务
# ============================================================
case "$SVC" in
    gateway|demo_app)
        MODULE="apps/${SVC}/server_runner.py"
        if [ ! -f "$MODULE" ]; then
            echo "❌ 入口模块不存在: $MODULE"
            exit 1
        fi
        echo "🌐 启动 Sanic 服务: $SVC → $MODULE"
        wait_for_nacos
        exec python "$MODULE"
        ;;
esac

# ============================================================
# 2. Taskiq Workers
# ============================================================
# 通用 worker 消费 3 个任务模块（新增任务模块在此追加）
WORKER_MODULES="backend.apps.async_task.tasks.email backend.apps.async_task.tasks.report backend.apps.async_task.tasks.scheduled"

# 优雅关闭参数（与 start_worker.sh 同源）。taskiq 默认 wait_tasks_timeout=None（无限等待
# 运行中任务），容器收到 SIGTERM 时若有任务在跑，子进程会一直等到被 SIGKILL（默认 stop
# grace 10s）→ 任务被强杀。这里限定上限，给运行中任务一段公平时间收尾，未 ack 的消息由
# RabbitMQ 重新投递。容器 stop_grace_period 应 ≥ 两者之和。
WAIT_TASKS_TIMEOUT="${WAIT_TASKS_TIMEOUT:-15}"   # 等待运行中任务的最长时间（秒）
SHUTDOWN_TIMEOUT="${SHUTDOWN_TIMEOUT:-6}"        # broker.shutdown() 关闭 AMQP 连接的最长时间（秒）
WORKER_STOP_FLAGS="--wait-tasks-timeout ${WAIT_TASKS_TIMEOUT} --shutdown-timeout ${SHUTDOWN_TIMEOUT}"

case "$SVC" in
    broker)
        echo "📦 启动通用 Taskiq Worker"
        exec taskiq worker "backend.apps.async_task:broker" $WORKER_MODULES $WORKER_STOP_FLAGS
        ;;
    email_broker)
        echo "📧 启动邮件 Worker"
        exec taskiq worker "backend.apps.async_task:email_broker" backend.apps.async_task.tasks.email $WORKER_STOP_FLAGS
        ;;
    report_broker)
        echo "📊 启动报表 Worker"
        exec taskiq worker "backend.apps.async_task:report_broker" backend.apps.async_task.tasks.report $WORKER_STOP_FLAGS
        ;;
esac

# ============================================================
# 3. Taskiq Scheduler
# ============================================================
if [ "$SVC" = "scheduler" ]; then
    SCHEDULER_MODULES="backend.apps.async_task.tasks.scheduled backend.apps.async_task.tasks.email backend.apps.async_task.tasks.report"
    echo "⏰ 启动 Taskiq Scheduler"
    exec taskiq scheduler "backend.apps.async_task.scheduler:scheduler" $SCHEDULER_MODULES
fi

# ============================================================
# 4. Alembic 数据库迁移（单链：common）
# ============================================================
if [ "$SVC" = "migrate" ]; then
    echo "🗄️  执行数据库迁移..."
    # Common 链 (apps_common_alembic_version)
    # alembic.ini 中 script_location = apps/common/alembic → 须从 /app/backend/ 执行
    echo "--- Common 链 (共享表：task_records / todos / users 等) ---"
    cd /app/backend
    alembic -c apps/common/alembic.ini upgrade head

    echo "✅ 迁移完成"
    exit 0
fi

echo "❌ 未知 SVC 值: $SVC"
exit 1
