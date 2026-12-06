#!/usr/bin/env bash
# 开发模式：后端 waitress (:8080) + 前端 Vite 热更新 (:5173)
# 前端通过 vite.config.ts 的 /api 代理转发到后端，页面直接访问 http://localhost:5173/
set -euo pipefail
cd "$(dirname "$0")/.."

if [ ! -d frontend/node_modules ]; then
    echo "[dev] 安装前端依赖…"
    (cd frontend && npm install)
fi

echo "[dev] 启动后端 http://localhost:${PORT:-8080}"
PORT="${PORT:-8080}" python -m app &
BACKEND_PID=$!
trap 'kill $BACKEND_PID 2>/dev/null || true' EXIT INT TERM

echo "[dev] 启动前端 http://localhost:5173"
cd frontend
npm run dev
