#!/bin/bash
# Taskiq Worker 守护进程管理脚本
# 用法: ./start_worker.sh {start|stop|restart|status} [broker_name]
#
# 示例:
#   ./start_worker.sh start              # 启动全部 broker worker
#   ./start_worker.sh stop               # 停止全部
#   ./start_worker.sh restart            # 重启全部
#   ./start_worker.sh status             # 查看状态
#   ./start_worker.sh start broker       # 只启动单个 broker（如 broker / email_broker / report_broker）

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR/.."
WORKING_DIR="$(pwd)"
PID_DIR="$SCRIPT_DIR/.pids"
LOG_DIR="$SCRIPT_DIR/logs"

# 使用项目虚拟环境的 taskiq
VENV_DIR="$SCRIPT_DIR/.venv"
TASKIQ_CMD="$VENV_DIR/bin/taskiq"

# 解除 SOCKS 代理：WSL2 开发机常设 ALL_PROXY=socks5://，httpx 创建 Client 时会为 socks5
# 建 transport，未装 socksio 直接 ImportError (联网任务失败)。
# 只留 HTTP 代理 (Clash 7897 同支持 http+socks)。与 services.sh 一致。
unset ALL_PROXY all_proxy

# ================== Broker 定义 ==================
# 脚手架仅保留 3 个通用队列：default(含定时任务) / email / report。
# 新增队列时在此追加映射，并同步 ALL_BROKERS。
declare -A BROKER_TASKS
BROKER_TASKS[broker]="backend.apps.async_task.tasks.email backend.apps.async_task.tasks.report backend.apps.async_task.tasks.scheduled"
BROKER_TASKS[email_broker]="backend.apps.async_task.tasks.email"
BROKER_TASKS[report_broker]="backend.apps.async_task.tasks.report"

ALL_BROKERS=(broker email_broker report_broker)

# ================== 优雅关闭参数 ==================
# taskiq worker 子进程收到 SIGTERM 后，会执行
#   await asyncio.wait(tasks, timeout=self.wait_tasks_timeout)
# 等待"运行中的任务"自然结束再退出（见 taskiq/receiver/receiver.py 的 runner()）。
# taskiq 默认 wait_tasks_timeout=None（无限等待）→ 一旦停止时有任务在执行（broker 队列
# 常跑 settle_income 等定时任务），子进程永不退出，守护脚本等不到优雅退出只能 SIGKILL
# （表现为「部分进程未响应 SIGTERM，发送 SIGKILL」）。配合默认 --workers 2（1 父 + 2 子），
# 没任务的子进程正常退出、有任务的子进程挂住，正是"部分"二字的由来。
# 这里显式限定上限：给在跑的任务一段公平时间收尾，超时则放弃（未 ack 的消息会被
# RabbitMQ 重新投递，配合各任务已有的幂等防护安全）。需要更慢/更快可经环境变量覆盖。
WAIT_TASKS_TIMEOUT="${WAIT_TASKS_TIMEOUT:-15}"   # 等待运行中任务的最长时间（秒）
SHUTDOWN_TIMEOUT="${SHUTDOWN_TIMEOUT:-6}"        # broker.shutdown() 关闭 AMQP 连接的最长时间（秒）

# ================== 工具函数 ==================

get_pid_file() {
    echo "$PID_DIR/worker_${1}.pid"
}

get_log_file() {
    echo "$LOG_DIR/worker_${1}.log"
}

is_running() {
    local pid_file="$1"
    if [ -f "$pid_file" ]; then
        local pid
        pid=$(cat "$pid_file")
        if kill -0 "$pid" 2>/dev/null; then
            return 0
        fi
        # PID 文件存在但进程不在，清理
        rm -f "$pid_file"
    fi
    return 1
}

# ================== RabbitMQ 就绪预检 ==================
# 用项目 venv 的 aio_pika 做一次真实 AMQP 握手探测（比纯 TCP 端口检查可靠，
# 因为端口早于 AMQP 协议层就绪会握手失败）。避免 worker 早于 RabbitMQ 就绪时崩溃循环。
wait_for_rabbitmq() {
    local max_wait=60
    local elapsed=0
    # 从项目配置读取 RabbitMQ URL（与 broker.py 的 RABBITMQ_URL 同源，兼容 dev/pro）
    local rabbitmq_url
    rabbitmq_url=$("$VENV_DIR/bin/python" -c "from backend.config import Config; print(Config.rabbitmq)" 2>/dev/null)
    if [ -z "$rabbitmq_url" ]; then
        echo "[worker] ⚠ 无法读取 RabbitMQ URL，跳过就绪预检"
        return 0
    fi
    echo "[worker] 等待 RabbitMQ 就绪..."
    while [ "$elapsed" -lt "$max_wait" ]; do
        if "$VENV_DIR/bin/python" -c "
import asyncio, aio_pika, sys
async def check():
    try:
        conn = await aio_pika.connect('${rabbitmq_url}', timeout=3)
        await conn.close()
        return True
    except Exception:
        return False
sys.exit(0 if asyncio.run(check()) else 1)
" 2>/dev/null; then
            echo "[worker] RabbitMQ 已就绪 (等待 ${elapsed}s)"
            return 0
        fi
        sleep 2
        elapsed=$((elapsed + 2))
    done
    echo "[worker] ⚠ RabbitMQ 在 ${max_wait}s 内未就绪，继续启动 (broker 将自行重试)"
    return 1
}

# ================== 单个 Broker 操作 ==================

start_single() {
    local broker_name="$1"
    local tasks="${BROKER_TASKS[$broker_name]}"
    local pid_file
    pid_file=$(get_pid_file "$broker_name")
    local log_file
    log_file=$(get_log_file "$broker_name")

    if is_running "$pid_file"; then
        echo "[worker] $broker_name 已在运行 (PID: $(cat "$pid_file"))"
        return 0
    fi

    echo "[worker] Starting: $broker_name (tasks: $tasks)"
    > "$log_file"
    nohup "$TASKIQ_CMD" worker "backend.apps.async_task:$broker_name" $tasks \
        --wait-tasks-timeout "$WAIT_TASKS_TIMEOUT" \
        --shutdown-timeout "$SHUTDOWN_TIMEOUT" \
        >> "$log_file" 2>&1 &
    local pid=$!
    echo "$pid" > "$pid_file"

    # 短暂等待验证进程是否存活
    sleep 0.5
    if kill -0 "$pid" 2>/dev/null; then
        echo "[worker] $broker_name started (PID: $pid)"
    else
        echo "[worker] $broker_name 启动失败，查看日志: $log_file"
        rm -f "$pid_file"
        return 1
    fi
}

# 进程匹配模式：锚定到本项目 venv 的 taskiq 路径（.venv/bin/taskiq）。
# 关键背景：同机上若并行跑着 Docker 容器里的 worker（如 scaffold-pro-worker-*，由
# docker-compose 起的 prod 容器），容器内 taskiq 在 /usr/local/bin/taskiq、属 root。
# 若用裸模式 "taskiq worker backend.apps.async_task:broker" 做 pgrep -f，会同时命中
# 这些容器 worker，而 dev 用户无权 signal root 进程(EPERM)→ SIGTERM/SIGKILL 全
# 失败 → 永杀不掉 → 误报「部分进程未响应 SIGTERM」。锚定 .venv/bin/taskiq 后只匹配
# 本脚本启动的 host dev worker（含孤儿），绝不碰容器 worker。
worker_pattern() {
    # ${TASKIQ_CMD#$SCRIPT_DIR/} 把绝对路径剥成 ".venv/bin/taskiq"，同时兼容绝对/相对
    # 两种 cmdline 形式（pgrep -f 做子串匹配，".venv/bin/taskiq worker ...:broker" 在
    # 两种形式下都是子串）。
    #
    # pgrep -f 走 ERE，"." 默认是通配符（任意字符）。这里把所有字面点转义成 "\."，
    # 既不影响正常匹配（字面点仍匹配字面点），又堵住误匹配 cmdline 里把点换成任意字符
    # 的畸形/临时进程（含本脚本被 `bash -c '...模式...'` 嵌入模式串时的自匹配自杀）。
    local raw="${TASKIQ_CMD#$SCRIPT_DIR/} worker backend.apps.async_task:${1}"
    echo "${raw//./\\.}"
}

stop_brokers() {
    # 并行优雅停止多个 broker：先向所有匹配进程一次性发 SIGTERM，统一等待退出，
    # 超时后再对残留进程 SIGKILL。避免串行 N×超时（5 个 broker 串行最坏可达 100s+）。
    #
    # 等待窗口必须 > taskiq 的 --wait-tasks-timeout + --shutdown-timeout：
    # taskiq 子进程收到 SIGTERM 后会先 await 运行中任务（默认无限等待，本脚本启动时已
    # 用 --wait-tasks-timeout 限定上限）再关 AMQP 连接（--shutdown-timeout）。窗口设为
    # 两者之和 + 5s 缓冲，正常情况（无任务在跑）子进程秒级退出，SIGKILL 仅留给真正卡死者。
    local brokers=("$@")
    local total_wait=$(( WAIT_TASKS_TIMEOUT + SHUTDOWN_TIMEOUT + 5 ))

    # 1. 向所有 host broker 的匹配进程发 SIGTERM（含 PID 文件指向之外的孤儿进程）
    for b in "${brokers[@]}"; do
        local pattern
        pattern=$(worker_pattern "$b")
        local pids
        pids=$(pgrep -f "$pattern" 2>/dev/null || true)
        if [ -n "$pids" ]; then
            echo "[worker] Stopping $b (PIDs: $(echo $pids | tr '\n' ' '))..."
            kill $pids 2>/dev/null || true
        else
            echo "[worker] $b 未在运行"
        fi
    done

    # 2. 统一等待所有进程退出（最多 total_wait 秒）
    local elapsed=0
    while [ "$elapsed" -lt "$total_wait" ]; do
        local alive=0
        for b in "${brokers[@]}"; do
            if pgrep -f "$(worker_pattern "$b")" >/dev/null 2>&1; then
                alive=1
                break
            fi
        done
        [ "$alive" = "0" ] && break
        sleep 1
        elapsed=$((elapsed + 1))
    done

    # 3. 残留进程 SIGKILL + 清理 PID 文件
    for b in "${brokers[@]}"; do
        local pattern
        pattern=$(worker_pattern "$b")
        local remaining
        remaining=$(pgrep -f "$pattern" 2>/dev/null || true)
        if [ -n "$remaining" ]; then
            echo "[worker] $b 部分进程未响应 SIGTERM（>${total_wait}s），发送 SIGKILL..."
            kill -9 $remaining 2>/dev/null || true
            sleep 0.5
        fi
        rm -f "$(get_pid_file "$b")"
        echo "[worker] $b stopped"
    done
}

status_single() {
    local broker_name="$1"
    # 与 stop 同源用 worker_pattern 判存活（能识别父进程崩溃后残留的孤儿子进程；
    # taskiq worker 默认 1 父 + 2 子，pid 文件只记父进程，单看 pid 文件会"撒谎"）。
    local pids
    pids=$(pgrep -f "$(worker_pattern "$broker_name")" 2>/dev/null | tr '\n' ' ')
    if [ -n "$pids" ]; then
        printf "  %-20s running (PIDs:%s)\n" "$broker_name" "$pids"
    else
        rm -f "$(get_pid_file "$broker_name")"
        printf "  %-20s stopped\n" "$broker_name"
    fi
}

# ================== 批量操作 ==================

do_start() {
    local target="${1:-all}"
    echo "Starting workers..."
    echo "Working directory: $WORKING_DIR"

    # 清空任务日志
    > "$LOG_DIR/tasks.log"

    wait_for_rabbitmq   # 就绪预检：等 RabbitMQ 可连后再启动 worker，避免启动竞态

    if [ "$target" = "all" ]; then
        for b in "${ALL_BROKERS[@]}"; do
            start_single "$b"
        done
    else
        if [ -z "${BROKER_TASKS[$target]}" ]; then
            echo "未知 broker: $target"
            echo "可选: ${ALL_BROKERS[*]}"
            exit 1
        fi
        start_single "$target"
    fi
}

do_stop() {
    local target="${1:-all}"
    echo "Stopping workers..."

    if [ "$target" = "all" ]; then
        stop_brokers "${ALL_BROKERS[@]}"
    else
        stop_brokers "$target"
    fi
}

do_restart() {
    local target="${1:-all}"
    do_stop "$target"
    sleep 1
    do_start "$target"
}

do_status() {
    echo "Worker status:"
    for b in "${ALL_BROKERS[@]}"; do
        status_single "$b"
    done
}

# =================- 主入口 ==================

ACTION="${1:-}"
TARGET="${2:-all}"

case "$ACTION" in
    start)   do_start "$TARGET" ;;
    stop)    do_stop "$TARGET" ;;
    restart) do_restart "$TARGET" ;;
    status)  do_status ;;
    *)
        echo "用法: $0 {start|stop|restart|status} [broker_name]"
        echo ""
        echo "命令:"
        echo "  start [broker]    启动 worker (默认: 全部)"
        echo "  stop [broker]     停止 worker (默认: 全部)"
        echo "  restart [broker]  重启 worker (默认: 全部)"
        echo "  status            查看所有 worker 状态"
        echo ""
        echo "可选 broker: ${ALL_BROKERS[*]}"
        exit 1
        ;;
esac
