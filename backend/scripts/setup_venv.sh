#!/usr/bin/env bash
# ============================================================
# 从 requirements.txt 重建 .venv —— 保证 dev 环境可复现
#
# 背景：dev 环境可能与 requirements.txt 漂移（手动 pip install 累积的包），
# 无重建脚本则新人/CI 无法重建一致环境。本脚本用标准 venv 从 requirements.txt
# 干净重建，对齐 Docker 生产构建链。
#
# 用法:
#   cd backend && bash scripts/setup_venv.sh
#   PY=python3.12 bash scripts/setup_venv.sh        # 指定解释器
#
# 注意：会覆盖现有 .venv（旧环境丢失）。切换前请先确认 requirements.txt
# 已补齐所需依赖。
# ============================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
BACKEND_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
VENV="$BACKEND_DIR/.venv"
PY="${PY:-python3.12}"

if ! command -v "$PY" >/dev/null 2>&1; then
  echo "错误: 找不到 $PY（项目固定 Python 3.12）" >&2
  exit 1
fi

echo "→ 在 $VENV 创建虚拟环境（$PY）"
"$PY" -m venv "$VENV"

echo "→ 升级 pip"
"$VENV/bin/python" -m pip install --upgrade pip

echo "→ 安装 requirements.txt"
"$VENV/bin/pip" install -r "$BACKEND_DIR/requirements.txt"

echo "✓ 完成。services.sh / start_worker.sh / start_scheduler.sh 使用的 .venv/bin/python 已就绪。"
