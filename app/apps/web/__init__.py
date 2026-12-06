"""SPA App：把构建产物（app/static/spa）作为单页应用外壳提供出去。

- ``/static/spa/*`` 由 Flask 的静态目录直接命中（哈希文件名可长缓存）；
- ``/`` 与任意前端路由由本蓝图返回 ``index.html``（history 模式 fallback）；
- 未构建时返回一段可读的提示页，而不是 500，便于首次启动排查。
"""
from app.apps.web.views import bp  # noqa: F401
