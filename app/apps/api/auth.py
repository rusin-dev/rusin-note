"""认证接口：会话、登录、注册、登出、改密。

校验规则与旧版 ``app/apps/auth/views.py`` 逐条对齐（用户名合法性、密码复杂度、
密码长度上限、是否开启注册），只是把「渲染模板 + 重定向」换成了 JSON 响应。
"""
from __future__ import annotations

from flask import g, make_response

from app.core import audit, config
from app.core.auth import (
    check_password_complexity,
    clear_session_cookie,
    create_session,
    delete_session,
    generate_salt,
    hash_password,
    hash_token,
    set_session_cookie,
    verify_password,
)
from app.core.config import get_password_requirements_description
from app.core.extensions import limiter
from app.core.feature_flags import feature_enabled
from app.core.i18n import t
from app.core.middleware import get_session_token
from app.core.notes import RESERVED_USERNAMES, is_admin_username, validate_username
from app.core.store import get_user, register_user
from app.core.utils import get_avatar_url
from app.apps.api import bp, body, csrf_token, fail, lang, login_required, msg, ok


def _user_payload(username: str) -> dict:
    user = get_user(username) or {}
    return {
        "name": username,
        "avatar": get_avatar_url(username),
        "is_admin": is_admin_username(username),
        "simple_mode": bool(user.get("simple_mode")),
        "created_at": user.get("created_at") or 0,
        "has_password": bool(user.get("hash")),
    }


_SESSION_FEATURES = (
    "share_links", "public_notes", "note_tags", "note_folders", "note_pins", "note_refs",
    "note_images", "note_attachments", "benben", "comments", "open_register",
    "register_password",
    "markdown_alerts", "heading_anchors", "latex_render", "code_highlight",
)


def _limit_write() -> str:
    return f"{config.RATE_MAX} per {config.RATE_WINDOW} second"


@bp.route("/auth/session")
def auth_session():
    """一次拿齐：当前用户、CSRF 令牌、站点信息与启用中的功能开关。"""
    username = getattr(g, "current_user", None)
    from app.apps.oauth import service as oauth_service
    from app.core import cap
    return ok({
        "authenticated": bool(username),
        "user": _user_payload(username) if username else None,
        "csrf": csrf_token(),
        "site": {"name": config.SITE_NAME or "如形の笔记"},
        "features": {key: feature_enabled(key) for key in _SESSION_FEATURES},
        "limits": {
            "max_note_size_kb": config.MAX_CONTENT_BYTES // 1024,
            "max_image_size_kb": config.MAX_IMAGE_SIZE_KB,
            "max_attachment_size_kb": config.MAX_ATTACHMENT_SIZE_KB,
            "benben_max_length": config.BENBEN_MAX_LENGTH,
        },
        # 人机验证（Cap）：开关 + 配置齐备才要求校验，前端据此渲染 widget
        "captcha": cap.required(),
        "cap_endpoint": cap.api_endpoint(),
        # 第三方登录入口：可用 = 总开关 ∧ 功能开关 ∧ 凭据已配置
        "oauth_providers": oauth_service.available_providers(),
    })


def _cap_ok(payload: dict) -> bool:
    """登录/注册前的人机验证：开关关闭时直接放行，否则交给 Cap 复核 token。"""
    from app.core import cap

    return cap.verify_payload(payload)


@bp.route("/auth/login", methods=["POST"])
def auth_login():
    payload = body()
    username = str(payload.get("username", "")).strip()
    password = str(payload.get("password", ""))

    if not _cap_ok(payload):
        return fail(msg("err_captcha"), 400, "captcha")

    if len(password) > config.PW_MAX_LENGTH:
        return fail(msg("err_login_failed"), 401, "login_failed")

    user = get_user(username)
    salt = user.get("salt") if isinstance(user, dict) else None
    hashed = user.get("hash") if isinstance(user, dict) else None
    if not (isinstance(salt, str) and salt and isinstance(hashed, str) and hashed):
        return fail(msg("err_login_failed"), 401, "login_failed")
    if not verify_password(password, salt, hashed):
        return fail(msg("err_login_failed"), 401, "login_failed")

    # 双因素：v2.0 前端未提供 2FA 界面，明确返回可识别的错误码而不是静默登录
    try:
        from app.apps.twofa import service as twofa_service
        if twofa_service.is_required(username):
            return fail("该账号已开启双因素认证，请在旧版界面完成验证",
                        409, "twofa_required")
    except Exception:
        pass

    token = create_session(username)
    # 登录发生在会话建立之前，请求钩子拿不到用户名，这里显式记审计日志
    audit.record(username, "登录", getattr(g, "client_ip", ""), "POST", "/api/v1/auth/login")
    resp = make_response(ok({
        "user": _user_payload(username),
        "csrf": csrf_token(),
    }))
    set_session_cookie(resp, token)
    return resp


@bp.route("/auth/register", methods=["POST"])
def auth_register():
    if not feature_enabled("open_register"):
        return fail(msg("err_feature_disabled"), 403, "feature_disabled")
    # 普通（密码）注册可被管理员单独关闭：关闭后只允许第三方授权（CP OAuth）建号
    if not feature_enabled("register_password"):
        return fail(msg("err_register_password_disabled"), 403, "register_disabled")

    payload = body()
    if payload.get("agree_terms") not in (True, 1, "1", "true"):
        return fail(msg("err_agree_terms"), 400, "terms")
    if not _cap_ok(payload):
        return fail(msg("err_captcha"), 400, "captcha")

    username = str(payload.get("username", "")).strip()
    password = str(payload.get("password", ""))
    confirm = str(payload.get("confirm", ""))

    if not validate_username(username):
        if username.lower() in RESERVED_USERNAMES or is_admin_username(username):
            return fail(msg("err_username_reserved"), 400, "username_reserved")
        return fail(msg("err_username_invalid"), 400, "username_invalid")
    if password != confirm:
        return fail(msg("err_password_mismatch"), 400, "password_mismatch")
    if not check_password_complexity(password):
        return fail(msg("err_password_weak",
                        req=get_password_requirements_description(lang())),
                    400, "password_weak")

    salt = generate_salt()
    hashed = hash_password(password, salt)
    if not register_user(username, {"salt": salt, "hash": hashed}):
        return fail(msg("err_username_taken"), 409, "username_taken")

    token = create_session(username)
    audit.record(username, "注册账号", getattr(g, "client_ip", ""), "POST", "/api/v1/auth/register")
    resp = make_response(ok({"user": _user_payload(username), "csrf": csrf_token()}, 201))
    set_session_cookie(resp, token)
    return resp


@bp.route("/auth/logout", methods=["POST"])
def auth_logout():
    token = get_session_token()
    if token:
        delete_session(token)
    resp = make_response(ok({"logged_out": True}))
    clear_session_cookie(resp)
    return resp


@bp.route("/auth/password", methods=["POST"])
@login_required
def auth_password():
    payload = body()
    username = g.current_user
    from app.apps.user.service import change_password

    error = change_password(
        username,
        str(payload.get("current", "")),
        str(payload.get("new", "")),
        str(payload.get("confirm", "")),
        keep_token_hash=hash_token(get_session_token() or ""),
        lang=lang(),
    )
    if error:
        key, params = error
        return fail(t(lang(), key, **params) if params else t(lang(), key),
                    400, key)
    return ok({"changed": True})
