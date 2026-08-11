#!/usr/bin/env bash
set -euo pipefail

# ============================================================
# Scaffold — 微服务管理脚本
# Usage:
#   ./services.sh start [service...]   启动服务（默认全部）
#   ./services.sh stop [service...]    停止服务
#   ./services.sh restart [service...] 重启服务
#   ./services.sh status               查看服务状态
# ============================================================

# 动态定位项目根（本脚本位于 backend/，项目根为其父目录）——保证 mv 改名后仍可定位
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
BACKEND_DIR="$SCRIPT_DIR"
PYTHON="$BACKEND_DIR/.venv/bin/python"
LOG_DIR="$BACKEND_DIR/logs"
PID_DIR="$BACKEND_DIR/.pids"
export PYTHONPATH="$PROJECT_ROOT"

# ==================== 开发环境代理配置（仅 services.sh，不进生产依赖）====================
# 背景：WSL2 开发机常全局设置 ALL_PROXY=socks5://（指向 Windows 宿主机 Clash 等代理）。
# httpx 在「创建 Client 对象」阶段就会为 ALL_PROXY 的 socks5 创建 SOCKS transport；
# 若 .venv 未装 socksio，创建直接抛 ImportError → 部分初始化失败。
# 解法：unset SOCKS 代理只保留 HTTP 代理（Clash 等代理端口同时支持 http+socks）。
# 生产部署：此 unset 仅作用于 services.sh 启动的开发进程；生产（docker/systemd）环境
#   不需要代理。如脚手架接入需要走代理的外部服务，在此追加对应域名到 NO_PROXY。
unset ALL_PROXY all_proxy
export NO_PROXY="${NO_PROXY:+$NO_PROXY,}localhost,127.0.0.1"
export no_proxy="$NO_PROXY"

mkdir -p "$LOG_DIR" "$PID_DIR"

# ---------- 服务定义 ----------
# 格式: 名称|启动入口|日志文件名
# 脚手架默认只起 gateway(8080) + demo_app(8084)。新增微服务在此追加。
SERVICES=(
    "gateway|apps/gateway/server_runner.py|gateway.log"
    "demo_app|apps/demo_app/server_runner.py|demo_app.log"
)

# ---------- 工具函数 ----------
get_field() {
    local idx=$1 svc=$2
    for s in "${SERVICES[@]}"; do
        IFS='|' read -r name entry log <<< "$s"
        [[ "$name" == "$svc" ]] || continue
        case "$idx" in
            1) echo "$name" ;;
            2) echo "$entry" ;;
            3) echo "$log" ;;
        esac
        return
    done
    echo ""
}

pid_of() {
    local pid_file="$PID_DIR/$1.pid"
    if [[ -f "$pid_file" ]]; then
        local pid
        pid=$(cat "$pid_file")
        if kill -0 "$pid" 2>/dev/null; then
            echo "$pid"
            return
        fi
    fi
    echo ""
}

is_running() { [[ -n "$(pid_of "$1")" ]]; }

# ---------- 子命令 ----------
do_start() {
    local targets=("$@")
    (( ${#targets[@]} == 0 )) && targets=($(for s in "${SERVICES[@]}"; do IFS='|' read -r n _ _ <<< "$s"; echo "$n"; done))

    for svc in "${targets[@]}"; do
        if is_running "$svc"; then
            echo "[跳过] $svc 已在运行 (PID $(pid_of "$svc"))"
            continue
        fi
        local entry log_file
        entry=$(get_field 2 "$svc")
        log_file=$(get_field 3 "$svc")
        if [[ -z "$entry" ]]; then
            echo "[错误] 未知服务: $svc"
            continue
        fi
        : > "$LOG_DIR/$log_file"
        nohup "$PYTHON" "$entry" >> "$LOG_DIR/$log_file" 2>&1 &
        local pid=$!
        echo "$pid" > "$PID_DIR/$svc.pid"
        echo "[启动] $svc (PID $pid) → logs/$log_file"
    done
}

do_stop() {
    local targets=("$@")
    (( ${#targets[@]} == 0 )) && targets=($(for s in "${SERVICES[@]}"; do IFS='|' read -r n _ _ <<< "$s"; echo "$n"; done))

    for svc in "${targets[@]}"; do
        local pid
        pid=$(pid_of "$svc")
        if [[ -z "$pid" ]]; then
            echo "[跳过] $svc 未运行"
            rm -f "$PID_DIR/$svc.pid"
            continue
        fi
        kill "$pid" 2>/dev/null || true
        # 等待进程退出（最多 10 秒）
        for _ in $(seq 1 20); do
            kill -0 "$pid" 2>/dev/null || break
            sleep 0.5
        done
        if kill -0 "$pid" 2>/dev/null; then
            kill -9 "$pid" 2>/dev/null || true
            echo "[停止] $svc (PID $pid) 强制终止"
        else
            echo "[停止] $svc (PID $pid)"
        fi
        rm -f "$PID_DIR/$svc.pid"
    done
}

do_restart() {
    do_stop "$@"
    # 清空共享日志文件（由 RotatingFileHandler 写入，重启时重新生成）
    : > "$LOG_DIR/app.log"
    do_start "$@"
}

do_status() {
    printf "%-15s %-8s %s\n" "服务" "状态" "PID"
    printf "%-15s %-8s %s\n" "————" "————" "————"
    for s in "${SERVICES[@]}"; do
        IFS='|' read -r name _ log <<< "$s"
        local pid
        pid=$(pid_of "$name")
        if [[ -n "$pid" ]]; then
            printf "%-15s \033[32m运行中\033[0m   %s\n" "$name" "$pid"
        else
            printf "%-15s \033[31m已停止\033[0m   -\n" "$name"
        fi
    done
}

# ---------- 主入口 ----------
usage() {
    echo "用法: $0 {start|stop|restart|status} [服务名...]"
    echo ""
    echo "可用服务:"
    for s in "${SERVICES[@]}"; do IFS='|' read -r n _ _ <<< "$s"; echo "  - $n"; done
    echo ""
    echo "示例:"
    echo "  $0 start              # 启动全部服务"
    echo "  $0 start demo_app     # 只启动 demo_app"
    echo "  $0 stop demo_app      # 停止单个服务（验证服务发现自愈）"
    echo "  $0 status             # 查看状态"
}

case "${1:-}" in
    start)   shift; do_start "$@" ;;
    stop)    shift; do_stop "$@" ;;
    restart) shift; do_restart "$@" ;;
    status)  do_status ;;
    -h|--help|help) usage ;;
    *)       usage; exit 1 ;;
esac
