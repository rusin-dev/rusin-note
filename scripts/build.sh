#!/usr/bin/env bash
# 构建前端并落到 app/static/spa（Flask 静态目录）
set -euo pipefail
cd "$(dirname "$0")/../frontend"

if [ ! -d node_modules ]; then
    echo "[build] 安装依赖…"
    npm install
fi

npm run build
echo "[build] 产物：$(cd ../app/static/spa && pwd)"
