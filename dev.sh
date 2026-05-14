#!/usr/bin/env bash
# 开发模式：Flask debug + 代码变更自动重载（等价于 python app.py --reload）。
# 用法：./dev.sh   或   ./dev.sh -- 其它会传给 app.py 的参数
set -euo pipefail
cd "$(dirname "$0")"

PYTHON="${PYTHON:-.venv/bin/python}"
if [[ ! -x "$PYTHON" ]]; then
  PYTHON="python3"
fi

# 监听端口与热重载在 Web「定时任务」/ 命令行中配置：需要热更新时追加 --reload，例如 ./start.sh --reload
exec caffeinate -di -- "$PYTHON" app.py --reload "$@"
