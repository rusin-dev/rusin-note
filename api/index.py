"""Vercel 无服务器入口（@vercel/python 构建器自动识别 WSGI app）。

SPA 产物随仓库入库（``app/static/spa``），由 ``vercel.json`` 的 ``includeFiles``
一并打包；前端路由由 ``app/apps/web`` 的 catch-all 回退到 ``index.html``。

无服务器环境没有本地磁盘，请绑定 Neon（自动注入 ``DATABASE_URL``）或
Upstash（``KV_REST_API_URL`` / ``KV_REST_API_TOKEN``），并设置
``RUSIN_SECRET_KEY``；切勿使用 sqlite/file 后端。
"""
from app import create_app

app = create_app()
