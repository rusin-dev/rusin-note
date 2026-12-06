#!/usr/bin/env bash
# 生产运行：优先 gunicorn（Linux），否则回退 waitress 入口 python -m app
set -euo pipefail
cd "$(dirname "$0")/.."

export PORT="${PORT:-8080}"

if [ ! -f app/static/spa/index.html ]; then
    echo "[run] 未找到前端产物，先构建…"
    bash scripts/build.sh
fi

if command -v gunicorn >/dev/null 2>&1; then
    exec gunicorn 'app.wsgi:app' -b "0.0.0.0:${PORT}" --workers 2 --threads 4
else
    exec python -m app
fi
