#!/usr/bin/env bash
# 在 macOS 下用 caffeinate 抑制「系统空闲睡眠」，便于长时间跑抓取与定时任务。
# -i : 只要子进程在运行，就阻止因空闲导致的睡眠（合盖/节能策略仍可能睡眠，见 man caffeinate）
set -euo pipefail
cd "$(dirname "$0")"

PYTHON="${PYTHON:-.venv/bin/python}"
if [[ ! -x "$PYTHON" ]]; then
  PYTHON="python3"
fi

# 监听端口与热重载在 Web「定时任务」/ 命令行中配置：需要热更新时追加 --reload，例如 ./start.sh --reload
exec caffeinate -di -- "$PYTHON" app.py "$@"
