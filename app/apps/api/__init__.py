"""JSON 接口层（``/api/v1``）：v2.0 单页应用的唯一数据入口。

设计约定
--------
- **只做编排，不重写业务**：所有写路径都调用 ``app/core`` 与既有 ``service``
  模块（storage/store/notes/auth/tags/pins/folders、images/attachments/user/
  notifications service），因此剪贴板写入、配额、限流、并发闸门等既有语义
  与旧版完全一致。
- **响应统一封装**：成功 ``{"ok": true, "data": ...}``；失败
  ``{"ok": false, "error": "<人类可读>", "code": "<机器可读>"}``。
- **CSRF**：整个蓝图从 Flask-WTF 的全局校验中豁免，改为在 ``before_request``
  校验 ``X-CSRFToken`` 请求头（前端从 ``GET /api/v1/auth/session`` 取得令牌）。
  这样 JSON 写请求既能保留 CSRF 防护，又不必把令牌塞进 body。
- **错误一律 JSON**：404/401/413/429/500 由 ``app/__init__.py`` 的全局处理器
  按 ``/api/`` 前缀分流（见 ``register_error_handlers``）。
"""
from __future__ import annotations

from functools import wraps

from flask import Blueprint, g, jsonify, request
from flask_wtf.csrf import ValidationError, generate_csrf, validate_csrf

from app.core import config
from app.core.extensions import csrf, limiter
from app.core.i18n import t

bp = Blueprint("api", __name__, url_prefix="/api/v1")

# 蓝图级豁免：CSRF 由下方 _csrf_guard 以请求头方式校验
csrf.exempt(bp)


# ---------------- 基础工具 ----------------


def ok(data=None, status: int = 200):
    return jsonify({"ok": True, "data": data}), status


def fail(message: str, status: int = 400, code: str | None = None):
    return jsonify({"ok": False, "error": message, "code": code}), status


def lang() -> str:
    return getattr(g, "lang", "zh")


def msg(key: str, **kw) -> str:
    try:
        return t(lang(), key, **kw)
    except Exception:
        return key


def body() -> dict:
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def current_username() -> str | None:
    return getattr(g, "current_user", None)


def login_required(fn):
    """未登录返回 401 JSON（不重定向，前端据此跳登录页）。"""

    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not current_username():
            return fail(msg("err_login_required"), 401, "unauthorized")
        return fn(*args, **kwargs)

    return wrapper


def csrf_token() -> str:
    return generate_csrf()


@bp.before_request
def _csrf_guard():
    """写方法必须带有效 CSRF 令牌（读取方法放行）。"""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return None
    token = request.headers.get("X-CSRFToken", "")
    if not token:
        payload = request.get_json(silent=True)
        if isinstance(payload, dict):
            token = payload.get("csrf_token", "") or ""
    try:
        validate_csrf(token)
    except ValidationError:
        return fail(msg("err_csrf"), 400, "csrf")
    except Exception:
        return fail(msg("err_csrf"), 400, "csrf")
    return None


@bp.route("/<path:unknown>", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
def api_not_found(unknown: str):
    """未知接口返回 JSON 404，避免前端 fetch 收到 HTML 错误页。"""
    return fail("Not Found", 404, "not_found")


# 路由模块：导入即注册（顺序无关，路由路径唯一）
from app.apps.api import admin as _admin  # noqa: E402,F401
from app.apps.api import auth as _auth  # noqa: E402,F401
from app.apps.api import files as _files  # noqa: E402,F401
from app.apps.api import notes as _notes  # noqa: E402,F401
from app.apps.api import oauth as _oauth  # noqa: E402,F401
from app.apps.api import public_notes as _public_notes  # noqa: E402,F401
from app.apps.api import settings as _settings  # noqa: E402,F401
from app.apps.api import shares as _shares  # noqa: E402,F401
from app.apps.api import social as _social  # noqa: E402,F401

__all__ = ["bp", "ok", "fail", "msg", "body", "login_required", "current_username",
           "csrf_token", "limiter", "config"]
