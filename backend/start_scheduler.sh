#!/bin/bash
# Taskiq Scheduler 守护进程管理脚本
# 用法: ./start_scheduler.sh {start|stop|restart|status}

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR/.."
WORKING_DIR="$(pwd)"
PID_FILE="$SCRIPT_DIR/.pids/scheduler.pid"
LOG_FILE="$SCRIPT_DIR/logs/scheduler.log"

# 使用项目虚拟环境的 taskiq
VENV_DIR="$SCRIPT_DIR/.venv"
TASKIQ_CMD="$VENV_DIR/bin/taskiq"

# 解除 SOCKS 代理：WSL2 开发机常设 ALL_PROXY=socks5://，httpx 创建 Client 时会为 socks5
# 建 transport，未装 socksio 直接 ImportError (联网任务失败)。
# 只留 HTTP 代理 (Clash 7897 同支持 http+socks)。与 services.sh 一致。
unset ALL_PROXY all_proxy

# 脚手架仅保留通用任务模块。新增定时任务模块时在此追加 import 路径，
# 否则该模块的 @broker.task(schedule=...) 不会被注册、定时器静默失效。
SCHEDULER_TASKS="backend.apps.async_task.tasks.scheduled backend.apps.async_task.tasks.email backend.apps.async_task.tasks.report"

is_running() {
    if [ -f "$PID_FILE" ]; then
        local pid
        pid=$(cat "$PID_FILE")
        if kill -0 "$pid" 2>/dev/null; then
            return 0
        fi
        rm -f "$PID_FILE"
    fi
    return 1
}

do_start() {
    if [ ! -x "$TASKIQ_CMD" ]; then
        echo "错误: 找不到 taskiq ($TASKIQ_CMD)"
        echo "请确保虚拟环境已创建并安装了依赖"
        return 1
    fi

    if is_running; then
        echo "Scheduler 已在运行 (PID: $(cat "$PID_FILE"))"
        return 0
    fi

    echo "Starting scheduler..."
    echo "Working directory: $WORKING_DIR"
    > "$LOG_FILE"
    nohup "$TASKIQ_CMD" scheduler backend.apps.async_task.scheduler:scheduler $SCHEDULER_TASKS \
        >> "$LOG_FILE" 2>&1 &
    local pid=$!
    echo "$pid" > "$PID_FILE"

    sleep 0.5
    if kill -0 "$pid" 2>/dev/null; then
        echo "Scheduler started (PID: $pid)"
    else
        echo "Scheduler 启动失败，查看日志: $LOG_FILE"
        rm -f "$PID_FILE"
        return 1
    fi
}

do_stop() {
    if ! is_running; then
        echo "Scheduler 未在运行"
        return 0
    fi

    local pid
    pid=$(cat "$PID_FILE")
    echo "Stopping scheduler (PID: $pid)..."
    kill "$pid" 2>/dev/null

    local i=0
    while kill -0 "$pid" 2>/dev/null && [ $i -lt 20 ]; do
        sleep 0.5
        i=$((i + 1))
    done

    if kill -0 "$pid" 2>/dev/null; then
        echo "Scheduler 未响应 SIGTERM，发送 SIGKILL..."
        kill -9 "$pid" 2>/dev/null
        sleep 0.5
    fi

    rm -f "$PID_FILE"
    echo "Scheduler stopped"
}

do_status() {
    if is_running; then
        echo "Scheduler running (PID: $(cat "$PID_FILE"))"
    else
        echo "Scheduler stopped"
    fi
}

case "${1:-}" in
    start)   do_start ;;
    stop)    do_stop ;;
    restart) do_stop; sleep 1; do_start ;;
    status)  do_status ;;
    *)
        echo "用法: $0 {start|stop|restart|status}"
        exit 1
        ;;
esac
