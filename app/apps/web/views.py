"""SPA 静态壳路由：返回前端构建产物 index.html（history 模式 fallback）。"""
from __future__ import annotations

import os

from flask import Blueprint, current_app, g, make_response, request, send_from_directory

from app.core import config
from app.core.auth import AUTH_HINT_COOKIE, session_cookie_max_age

bp = Blueprint("web", __name__)

_SPA_HINT = """<!doctype html><html lang="zh"><head><meta charset="utf-8">
<title>前端尚未构建</title><style>body{font:15px/1.7 -apple-system,Segoe UI,Roboto,sans-serif;
margin:0;padding:48px;background:#f6f8fb;color:#10233f}code{background:#eef2f7;padding:2px 6px;border-radius:4px}
pre{background:#fff;border:1px solid #e2e8f0;border-radius:10px;padding:16px;overflow:auto}</style></head><body>
<h1>前端构建产物缺失</h1>
<p>服务端已就绪，但 <code>app/static/spa/index.html</code> 不存在。请先构建前端：</p>
<pre>cd frontend
npm install
npm run build</pre>
<p>构建完成后刷新本页即可。</p></body></html>"""


def _spa_dir() -> str:
    return os.path.join(current_app.root_path, "static", "spa")


def _spa_available() -> bool:
    return os.path.isfile(os.path.join(_spa_dir(), "index.html"))


def _with_auth_hint(resp):
    """返回文档时补齐登录提示 Cookie。

    ``rusin_auth_hint`` 只在登录响应里写过；老会话（提示 Cookie 上线前登录的）、
    换过浏览器、Cookie 被单独清掉时，浏览器里有会话却没有提示，SPA 首屏就会把
    已登录用户当匿名处理——先渲染登录页再跳走。这里在文档响应里顺手补一个：
    Set-Cookie 先于页面脚本生效，前端首屏读到提示就会等会话接口再决定渲染哪页。

    只补「已登录且缺失」这一种情况，正常登录不产生重复 Set-Cookie。
    """
    try:
        if not getattr(g, "current_user", None):
            return resp
        if request.cookies.get(AUTH_HINT_COOKIE):
            return resp
        resp.set_cookie(AUTH_HINT_COOKIE, value="1", max_age=session_cookie_max_age(),
                        httponly=False, samesite="Lax",
                        secure=config.SECURE_COOKIES, path="/")
    except Exception:  # 提示 Cookie 只是优化，任何异常都不该影响页面返回
        pass
    return resp


@bp.route("/")
def index():
    if not _spa_available():
        return make_response(_SPA_HINT, 503)
    resp = make_response(send_from_directory(_spa_dir(), "index.html"))
    # index.html 不缓存：发版后浏览器必须拿到新的资源引用
    resp.headers["Cache-Control"] = "no-store, must-revalidate"
    return _with_auth_hint(resp)


@bp.route("/<path:path>")
def spa_fallback(path: str):
    """任意前端路由都回退到 index.html；带扩展名的缺失文件仍走 404。

    这样 /notes/xxx 这类客户端路由可以刷新，而 /foo.js 这类资源缺失不会被
    静默返回 HTML（否则浏览器会报 MIME 错误，难以定位）。
    """
    if not _spa_available():
        return make_response(_SPA_HINT, 503)
    if path.startswith("api/") or path.startswith("static/"):
        return make_response("Not Found", 404)
    if "." in os.path.basename(path):
        return make_response("Not Found", 404)
    resp = make_response(send_from_directory(_spa_dir(), "index.html"))
    resp.headers["Cache-Control"] = "no-store, must-revalidate"
    return _with_auth_hint(resp)
