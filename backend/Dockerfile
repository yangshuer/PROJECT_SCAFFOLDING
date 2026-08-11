# -*- coding: utf-8 -*-
# Scaffold 后端 Docker 镜像 — 单一镜像，通过 $SVC 环境变量分发到不同服务
#
# 构建:
#   docker build -t scaffold-backend:latest -f backend/Dockerfile backend
#   （构建上下文 = backend/ 目录）
#
# 运行示例:
#   docker run -e SVC=gateway -e SERVER_START_MODE=pro --env-file config/.env.prod scaffold-backend:latest
#
# 镜像内目录布局:
#   /app/backend/     ← 源码（apps/, config/, core/, general/, security/）
#   /app/backend/docker/entrypoint.sh
#   PYTHONPATH=/app   ← 使 from backend.config import Config 正确解析

FROM python:3.12-slim-bookworm

LABEL org.opencontainers.image.title="Scaffold Backend"
LABEL org.opencontainers.image.description="企业级 Sanic 微服务脚手架后端"

# ---- 系统依赖 ----
# tini:           轻量 init，处理信号转发 + 僵尸进程回收
# tzdata:         时区数据（Asia/Shanghai）
# ca-certificates: HTTPS 证书验证
RUN apt-get update && apt-get install -y --no-install-recommends \
    tini \
    tzdata \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# 时区设为北京时间
ENV TZ=Asia/Shanghai
RUN ln -snf /usr/share/zoneinfo/$TZ /etc/localtime && echo $TZ > /etc/timezone

# ---- 应用环境 ----
WORKDIR /app/backend
ENV PYTHONPATH=/app
ENV PYTHONUNBUFFERED=1
ENV SERVER_START_MODE=pro

# ---- Python 依赖 ----
COPY requirements.txt .
# 用清华 PyPI 镜像加速构建（国内直连较慢；海外构建可去掉 -i）
RUN pip install --no-cache-dir -i https://pypi.tuna.tsinghua.edu.cn/simple \
    -r requirements.txt \
    && rm requirements.txt

# ---- 源码 ----
COPY . .

# ---- 入口 ----
# docker/entrypoint.sh 会在 COPY 时一并带入
RUN chmod +x docker/entrypoint.sh 2>/dev/null; true

ENTRYPOINT ["/usr/bin/tini", "--", "docker/entrypoint.sh"]
