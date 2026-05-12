#!/usr/bin/env bash
# x-agent 一键安装依赖：创建 .venv 并安装 requirements（macOS 含 PyObjC；Linux 使用精简依赖）。
set -euo pipefail
cd "$(dirname "$0")"

echo "[x-agent] 工作目录: $(pwd)"

pick_python() {
  if [[ -n "${PYTHON:-}" ]]; then
    if [[ -x "${PYTHON}" ]]; then
      echo "${PYTHON}"
      return
    fi
    if command -v "${PYTHON}" >/dev/null 2>&1; then
      echo "${PYTHON}"
      return
    fi
  fi
  if command -v python3.12 >/dev/null 2>&1; then echo "python3.12"; return; fi
  if command -v python3.11 >/dev/null 2>&1; then echo "python3.11"; return; fi
  if command -v python3.10 >/dev/null 2>&1; then echo "python3.10"; return; fi
  if command -v python3 >/dev/null 2>&1; then echo "python3"; return; fi
  echo ""
}

BASE_PY="$(pick_python)"
if [[ -z "${BASE_PY}" ]]; then
  echo "[x-agent] 错误：未找到 python3（需要 3.10+）。请先安装 Python： https://www.python.org/downloads/"
  exit 1
fi

if ! "${BASE_PY}" -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)"; then
  echo "[x-agent] 错误：当前 Python 版本过低，需要 3.10 及以上。当前为："
  "${BASE_PY}" -c "import sys; print(sys.version)"
  exit 1
fi

if [[ ! -d .venv ]]; then
  echo "[x-agent] 创建虚拟环境 .venv ..."
  "${BASE_PY}" -m venv .venv
else
  echo "[x-agent] 已存在 .venv，跳过创建。"
fi

VPY=".venv/bin/python"
if [[ ! -x "${VPY}" ]]; then
  echo "[x-agent] 错误：.venv/bin/python 不存在或不可执行。"
  exit 1
fi

if ! "${VPY}" -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)"; then
  echo "[x-agent] 错误：当前 .venv 里的 Python 低于 3.10。请删除文件夹 .venv 后重新运行本脚本。"
  exit 1
fi

echo "[x-agent] 虚拟环境 Python: $("${VPY}" -c 'import sys; print(sys.executable)')"
echo "[x-agent] Python 版本: $("${VPY}" -c 'import sys; print(sys.version.split()[0])')"

"${VPY}" -m pip install --upgrade pip

OS="$(uname -s 2>/dev/null || echo unknown)"
REQ_FILE="requirements.txt"
if [[ "${OS}" != "Darwin" ]]; then
  REQ_FILE="requirements-windows.txt"
  echo "[x-agent] 当前系统为 ${OS}，使用 ${REQ_FILE}（不含 PyObjC）。"
fi

ONLY_BINARY="${ONLY_BINARY:-0}"
if [[ "${ONLY_BINARY}" == "1" ]]; then
  echo "[x-agent] 使用 pip --only-binary=:all:（缓解部分包源码编译失败）..."
  "${VPY}" -m pip install --only-binary=:all: -r "${REQ_FILE}"
else
  if ! "${VPY}" -m pip install -r "${REQ_FILE}"; then
    echo "[x-agent] 常规安装失败。若你在 macOS 且卡在 PyObjC 编译，可重试："
    echo "  ONLY_BINARY=1 ./install.sh"
    exit 1
  fi
fi

echo "[x-agent] 安装完成。启动服务请执行: ./start.sh"
echo "[x-agent] 开发热重载: ./start.sh --reload"
