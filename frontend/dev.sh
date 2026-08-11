#!/bin/bash
# 前端开发服务器守护进程管理脚本
# 用法: ./dev.sh {start|stop|restart|status|logs} [服务名]
# 服务名: admin | webapp | all (默认 all)

set -euo pipefail

# ===================== 配置 =====================
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PID_DIR="${SCRIPT_DIR}/.pids"
LOG_DIR="${SCRIPT_DIR}/.logs"

# 前端项目列表: 名称|子目录|端口
# 脚手架仅两端：admin(B 端 5173) + webapp(C 端 5174)。
PROJECTS=(
    "admin|admin|5173"
    "webapp|webapp|5174"
)

# ===================== 工具函数 =====================

ensure_dirs() { mkdir -p "${PID_DIR}" "${LOG_DIR}"; }

# 输出匹配的项目行（名称|子目录|端口），每行一条
get_targets() {
    local filter="${1:-all}"
    if [[ "$filter" == "all" ]]; then
        for p in "${PROJECTS[@]}"; do echo "$p"; done
    else
        for p in "${PROJECTS[@]}"; do
            local name="${p%%|*}"
            if [[ "$name" == "$filter" ]]; then echo "$p"; return 0; fi
        done
        echo "错误: 未知服务名 '${filter}'，可选: $(get_names) 或 all" >&2
        return 1
    fi
}

get_names() {
    local first=true
    for p in "${PROJECTS[@]}"; do
        local name="${p%%|*}"
        if $first; then printf "%s" "$name"; first=false
        else printf ", %s" "$name"; fi
    done
}

is_alive() { local pid="$1"; [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null; }

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[0;33m'; CYAN='\033[0;36m'; NC='\033[0m'
log_info()  { echo -e "${GREEN}[INFO]${NC}  $*"; }
log_warn()  { echo -e "${YELLOW}[WARN]${NC}  $*"; }
log_error() { echo -e "${RED}[ERROR]${NC} $*"; }

# ===================== 核心操作 =====================

do_start_one() {
    local name="$1" subdir="$2" port="$3"
    local pid_file="${PID_DIR}/${name}.pid"
    local log_file="${LOG_DIR}/${name}.log"
    local project_dir="${SCRIPT_DIR}/${subdir}"

    if [[ -f "$pid_file" ]]; then
        local old_pid; old_pid=$(cat "$pid_file")
        if is_alive "$old_pid"; then
            log_warn "${name} 已在运行 (PID: ${old_pid}, 端口: ${port})"
            return 0
        else
            rm -f "$pid_file"
        fi
    fi

    # 等待端口释放（重启场景下端口可能短暂占用）
    local port_wait=0
    while command -v ss &>/dev/null && ss -tlnp 2>/dev/null | grep -q ":${port} "; do
        if [[ $port_wait -ge 5 ]]; then
            log_error "${name} 端口 ${port} 等待超时仍被占用"
            return 1
        fi
        [[ $port_wait -eq 0 ]] && log_info "${name} 等待端口 ${port} 释放..."
        sleep 1; port_wait=$((port_wait + 1))
    done

    # 检查 node_modules
    if [[ ! -d "${project_dir}/node_modules" ]]; then
        log_warn "${name} 缺少 node_modules，正在安装依赖..."
        (cd "$project_dir" && npm install) || { log_error "${name} 依赖安装失败"; return 1; }
    fi

    log_info "启动 ${name} (端口: ${port})..."
    nohup bash -c "cd '${project_dir}' && exec npx vite --host" > "${log_file}" 2>&1 &
    local pid=$!
    echo "$pid" > "$pid_file"

    sleep 2
    if is_alive "$pid"; then
        log_info "${name} 启动成功 (PID: ${pid}, 端口: ${port}, 日志: ${log_file})"
    else
        log_error "${name} 启动失败，请查看日志: ${log_file}"
        rm -f "$pid_file"
        return 1
    fi
}

kill_port_process() {
    local port="$1"
    command -v ss &>/dev/null || return
    local pids
    pids=$(ss -tlnp 2>/dev/null | grep ":${port} " | grep -oP 'pid=\K[0-9]+' | sort -u)
    for p in $pids; do kill "$p" 2>/dev/null || true; done
}

do_stop_one() {
    local name="$1" subdir="$2" port="$3"
    local pid_file="${PID_DIR}/${name}.pid"
    local stopped=false

    if [[ -f "$pid_file" ]]; then
        local pid; pid=$(cat "$pid_file")
        if is_alive "$pid"; then
            log_info "停止 ${name} (PID: ${pid})..."
            kill -- -"$pid" 2>/dev/null || kill "$pid" 2>/dev/null || true
            local waited=0
            while is_alive "$pid" && [[ $waited -lt 5 ]]; do sleep 1; waited=$((waited + 1)); done
            if is_alive "$pid"; then
                log_warn "${name} 未响应 SIGTERM，发送 SIGKILL..."
                kill -9 "$pid" 2>/dev/null || true; sleep 1
            fi
            stopped=true
        else
            log_warn "${name} 进程已不存在 (PID: ${pid})，清理 PID 文件"
        fi
        rm -f "$pid_file"
    fi

    if command -v ss &>/dev/null && ss -tlnp 2>/dev/null | grep -q ":${port} "; then
        log_info "${name} 端口 ${port} 仍有残留进程，强制清理..."
        kill_port_process "$port"; sleep 1; stopped=true
    fi

    if $stopped; then log_info "${name} 已停止"; else log_warn "${name} 未在运行"; fi
}

do_status() {
    echo ""
    echo -e "${CYAN}前端开发服务器状态${NC}"
    echo "────────────────────────────────────────"
    printf "%-12s %-8s %-8s %s\n" "服务" "状态" "PID" "端口"
    echo "────────────────────────────────────────"
    for p in "${PROJECTS[@]}"; do
        IFS='|' read -r name subdir port <<< "$p"
        local pid_file="${PID_DIR}/${name}.pid"
        local status="${RED}已停止${NC}"; local pid="-"
        if [[ -f "$pid_file" ]]; then
            pid=$(cat "$pid_file")
            if is_alive "$pid"; then status="${GREEN}运行中${NC}"
            else status="${YELLOW}僵尸${NC}"; pid="${pid}(已死)"; fi
        fi
        echo -e "$(printf "%-12s" "$name") ${status}  ${pid}  端口:${port}"
    done
    echo "────────────────────────────────────────"
    echo ""
}

do_logs() {
    local filter="${1:-all}"
    local targets; targets=$(get_targets "$filter") || return 1
    local log_files=()
    while IFS= read -r p; do
        IFS='|' read -r name subdir port <<< "$p"
        local log_file="${LOG_DIR}/${name}.log"
        [[ -f "$log_file" ]] && log_files+=("$log_file") || log_warn "${name} 暂无日志文件"
    done <<< "$targets"
    [[ ${#log_files[@]} -eq 0 ]] && { log_warn "没有可查看的日志文件"; return 0; }
    echo -e "${CYAN}跟踪日志 (Ctrl+C 退出):${NC}"
    tail -f "${log_files[@]}"
}

usage() {
    echo "前端开发服务器管理脚本"
    echo ""
    echo "用法: $0 <命令> [服务名]"
    echo ""
    echo "命令:"
    echo "  start [服务名]    启动服务 (默认: all)"
    echo "  stop [服务名]     停止服务 (默认: all)"
    echo "  restart [服务名]  重启服务 (默认: all)"
    echo "  status            查看所有服务状态"
    echo "  logs [服务名]     查看日志 (默认: all，Ctrl+C 退出)"
    echo ""
    echo "服务名: $(get_names), all"
}

main() {
    ensure_dirs
    local cmd="${1:-}"; local target="${2:-all}"
    case "$cmd" in
        start)
            local targets; targets=$(get_targets "$target") || exit 1
            while IFS= read -r p; do IFS='|' read -r name subdir port <<< "$p"; do_start_one "$name" "$subdir" "$port" || true; done <<< "$targets" ;;
        stop)
            local targets; targets=$(get_targets "$target") || exit 1
            while IFS= read -r p; do IFS='|' read -r name subdir port <<< "$p"; do_stop_one "$name" "$subdir" "$port" || true; done <<< "$targets" ;;
        restart)
            local targets; targets=$(get_targets "$target") || exit 1
            while IFS= read -r p; do IFS='|' read -r name subdir port <<< "$p"; do_stop_one "$name" "$subdir" "$port" || true; done <<< "$targets"
            while IFS= read -r p; do IFS='|' read -r name subdir port <<< "$p"; do_start_one "$name" "$subdir" "$port" || true; done <<< "$targets" ;;
        status) do_status ;;
        logs) do_logs "$target" ;;
        *) usage; exit 1 ;;
    esac
}

main "$@"
