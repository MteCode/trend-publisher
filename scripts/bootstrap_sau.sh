#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENDOR="$ROOT/vendor/social-auto-upload"
PYTHON=""

for candidate in python3.12 python3.11 python3.10; do
  if command -v "$candidate" >/dev/null 2>&1; then
    PYTHON="$(command -v "$candidate")"
    break
  fi
done

if [[ -z "$PYTHON" ]]; then
  echo "需要 Python 3.10、3.11 或 3.12；主程序的 Python 3.9 不能安装发布器。" >&2
  exit 1
fi

if [[ ! -d "$VENDOR/.git" ]]; then
  mkdir -p "$ROOT/vendor"
  git clone --depth 1 https://github.com/dreammis/social-auto-upload.git "$VENDOR"
fi

if [[ ! -d "$VENDOR/.venv" ]]; then
  "$PYTHON" -m venv "$VENDOR/.venv"
fi
"$VENDOR/.venv/bin/python" -m pip install -e "$VENDOR"
"$VENDOR/.venv/bin/patchright" install chromium

cat <<EOF

发布器安装完成。请在 $ROOT/.env 设置：
TP_SAU_COMMAND=$VENDOR/.venv/bin/sau
TP_SAU_WORKDIR=$VENDOR

然后登录你自己的账号（示例别名为 creator）：
$VENDOR/.venv/bin/sau xiaohongshu login --account creator
$VENDOR/.venv/bin/sau douyin login --account creator
EOF
