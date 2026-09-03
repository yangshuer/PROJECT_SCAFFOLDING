#!/bin/bash
# ============================================================
# Scaffold Jenkins 一键管理脚本
#
# 用法:
#   ./docker/jenkins-setup.sh build     # 构建 Jenkins 镜像
#   ./docker/jenkins-setup.sh start     # 启动 Jenkins 容器
#   ./docker/jenkins-setup.sh stop      # 停止 Jenkins 容器
#   ./docker/jenkins-setup.sh restart   # 重启 Jenkins 容器
#   ./docker/jenkins-setup.sh status    # 查看状态
#   ./docker/jenkins-setup.sh logs      # 查看日志
#   ./docker/jenkins-setup.sh password  # 获取初始 admin 密码
#   ./docker/jenkins-setup.sh all       # build + start + 显示密码
# ============================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
COMPOSE_FILE="$SCRIPT_DIR/docker-compose.jenkins.yml"
# REPO_HOST_DIR：仓库宿主绝对路径，同路径挂载进容器（见 compose 文件头注释）
export REPO_HOST_DIR="${REPO_HOST_DIR:-$REPO_ROOT}"
COMPOSE_CMD="env REPO_HOST_DIR=$REPO_HOST_DIR docker compose -f $COMPOSE_FILE"

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[0;33m'
CYAN='\033[0;36m'
NC='\033[0m'

log_info()  { echo -e "${GREEN}[INFO]${NC}  $*"; }
log_warn()  { echo -e "${YELLOW}[WARN]${NC}  $*"; }
log_error() { echo -e "${RED}[ERROR]${NC} $*"; }

# ── 构建 Jenkins 镜像 ──
do_build() {
    log_info "构建 Jenkins CI/CD 镜像 (scaffold-jenkins:latest)..."
    cd "$REPO_ROOT"
    docker build --network host -t scaffold-jenkins:latest -f docker/Dockerfile.jenkins docker/
    log_info "镜像构建完成"
    docker images scaffold-jenkins:latest --format "  {{.Repository}}:{{.Tag}} | {{.Size}} | {{.CreatedAt}}"
}

# ── 启动 ──
do_start() {
    # 探测宿主机 docker 组 GID，注入 compose 的 group_add
    local docker_gid
    docker_gid=$(getent group docker | cut -d: -f3)
    export DOCKER_GID="$docker_gid"
    log_info "宿主机 docker 组 GID = $docker_gid"

    log_info "启动 Jenkins 容器 (REPO_HOST_DIR=$REPO_HOST_DIR)..."
    cd "$REPO_ROOT"
    $COMPOSE_CMD up -d

    log_info "等待 Jenkins 就绪 (约 30-60 秒)..."
    for i in $(seq 1 30); do
        if curl -s -o /dev/null -w '%{http_code}' http://localhost:8088/login 2>/dev/null | grep -q 200; then
            log_info "Jenkins 已就绪！"
            break
        fi
        sleep 2
    done

    echo ""
    echo -e "${CYAN}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
    echo -e "${CYAN}  Jenkins:  http://localhost:8088${NC}"
    echo -e "${CYAN}  Pipeline Job 指向: ${REPO_HOST_DIR}/Jenkinsfile${NC}"
    echo -e "${CYAN}  （记得把 Jenkinsfile 头部 REPO_ROOT 改为 ${REPO_HOST_DIR}）${NC}"
    echo -e "${CYAN}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
    echo ""
    do_password
}

# ── 停止 ──
do_stop() {
    log_info "停止 Jenkins..."
    $COMPOSE_CMD down
}

# ── 重启 ──
do_restart() {
    do_stop
    sleep 2
    do_start
}

# ── 状态 ──
do_status() {
    $COMPOSE_CMD ps
}

# ── 日志 ──
do_logs() {
    $COMPOSE_CMD logs -f --tail=100
}

# ── 获取初始密码 ──
do_password() {
    if docker ps --format '{{.Names}}' | grep -q scaffold-jenkins; then
        local pwd
        pwd=$(docker exec scaffold-jenkins cat /var/jenkins_home/secrets/initialAdminPassword 2>/dev/null || echo "")
        if [ -n "$pwd" ]; then
            echo -e "${YELLOW}初始 Admin 密码: ${GREEN}$pwd${NC}"
        else
            log_warn "初始密码已过期或已创建管理员账户"
        fi
    else
        log_warn "Jenkins 容器未运行"
    fi
}

# ── 一键全部 ──
do_all() {
    do_build
    echo ""
    do_start
}

# ── 用法 ──
usage() {
    echo "Scaffold Jenkins 部署脚本"
    echo ""
    echo "用法: $0 <命令>"
    echo ""
    echo "命令:"
    echo "  build      构建 Jenkins 镜像"
    echo "  start      启动 Jenkins"
    echo "  stop       停止 Jenkins"
    echo "  restart    重启 Jenkins"
    echo "  status     查看容器状态"
    echo "  logs       查看日志 (Ctrl+C 退出)"
    echo "  password   获取初始 admin 密码"
    echo "  all        build + start + 显示密码"
    echo ""
    echo "环境变量:"
    echo "  REPO_HOST_DIR  仓库宿主绝对路径（默认自动取本脚本所在仓库根）"
}

# ── 入口 ──
CMD="${1:-}"
case "$CMD" in
    build)    do_build ;;
    start)    do_start ;;
    stop)     do_stop ;;
    restart)  do_restart ;;
    status)   do_status ;;
    logs)     do_logs ;;
    password) do_password ;;
    all)      do_all ;;
    *)        usage; exit 1 ;;
esac
