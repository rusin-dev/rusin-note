"""注册、登录、登出、语言切换"""
import urllib.parse
from flask import (
    Blueprint, abort, g, jsonify, make_response, redirect, render_template,
    request, session,
)

from app.core import audit, config
from app.core.auth import (
    check_password_complexity,
    clear_session_cookie,
    create_session,
    delete_session,
    generate_salt,
    hash_password,
    set_session_cookie,
    verify_password,
)
from app.core.extensions import limiter
from app.core.feature_flags import feature_enabled, require_feature
from app.core.i18n import LANG_COOKIE, t
from app.core import login_next
from app.core.notes import RESERVED_USERNAMES, is_admin_username, validate_username
from app.core.store import get_user, register_user
from app.core.middleware import get_session_token


bp = Blueprint("auth", __name__)

# 2FA 待验证标记的会话键（与 app/apps/twofa/views.py 保持一致）
PENDING_2FA_KEY = "pending_2fa"


def _login_ctx(with_captcha: bool = False):
    """登录/注册页上下文：启用的第三方登录 Provider；with_captcha 为真且开关
    打开时按配置签发一次性验证码（滑动拼图或图形码）。"""
    from app.apps.oauth import service as oauth_service
    ctx = {
        "oauth_providers": oauth_service.available_providers(),
        "captcha_enabled": False, "captcha_type": "", "captcha_token": "",
        "captcha_svg": "", "captcha_slide": None,
    }
    if with_captcha and feature_enabled("login_captcha"):
        from app.core import captcha
        ch = captcha.build_challenge()
        ctx.update({
            "captcha_enabled": True,
            "captcha_type": ch["type"],
            "captcha_token": ch["token"],
        })
        if ch["type"] == "image":
            ctx["captcha_svg"] = ch["svg"]
        else:
            ctx["captcha_slide"] = ch["slide"]
    return ctx


# ---------- GET ----------

@bp.route("/register", methods=["GET"])
@require_feature("open_register")
@limiter.limit(lambda: f"{config.GET_RATE_MAX} per {config.GET_RATE_WINDOW} second")
def register_get():
    # 「普通注册」被单独关闭时仍给出页面，但只渲染说明与登录入口（第三方注册走 /login）
    password_open = feature_enabled("register_password")
    error = "" if password_open else t(getattr(g, "lang", "zh"), "err_register_password_disabled")
    resp = make_response(render_template(
        "auth/register.html", error=error, password_register_open=password_open,
        **_login_ctx(with_captcha=True)))
    resp.headers["Cache-Control"] = "no-store"
    return resp


@bp.route("/login", methods=["GET"])
@limiter.limit(lambda: f"{config.GET_RATE_MAX} per {config.GET_RATE_WINDOW} second")
def login_get():
    lang = getattr(g, "lang", "zh")
    err_key = request.args.get("oauth_error", "")
    error = t(lang, err_key) if err_key else ""
    resp = make_response(render_template("auth/login.html", error=error, **_login_ctx(with_captcha=True)))
    # 防止浏览器缓存/BFCache 回退到旧版页面
    resp.headers["Cache-Control"] = "no-store"
    return resp


@bp.route("/login/captcha", methods=["GET"])
@limiter.limit(lambda: f"{config.GET_RATE_MAX} per {config.GET_RATE_WINDOW} second")
def login_captcha_refresh():
    """刷新验证码：按配置返回新的一次性图形码（token+svg）或滑动拼图挑战。"""
    from app.core import captcha
    if not feature_enabled("login_captcha"):
        abort(404)
    ch = captcha.build_challenge()
    out = {"type": ch["type"], "token": ch["token"]}
    if ch["type"] == "image":
        out["svg"] = ch["svg"]
    else:
        out.update(ch["slide"])
    return jsonify(out)


@bp.route("/login/captcha/verify", methods=["POST"])
@limiter.limit(lambda: f"{config.GET_RATE_MAX} per {config.GET_RATE_WINDOW} second")
def login_captcha_verify():
    """松手即校验：消耗一次性滑动挑战并累计 IP 风险；对齐才写 session 预校验，
    供表单提交复用。仅返回 ok，不泄露缺口/可疑度（防对齐 oracle 与打草惊蛇）。"""
    from app.core import captcha
    if not feature_enabled("login_captcha"):
        abort(404)
    if captcha.current_type() != "slide":
        return jsonify({"ok": False}), 400
    ok = captcha.verify_form(request.form, g.client_ip)
    if ok:
        captcha.mark_slide_verified(request.form.get("captcha_token", ""))
    return jsonify({"ok": bool(ok)})


@bp.route("/logout", methods=["POST"])
def logout():
    token = get_session_token()
    if token:
        delete_session(token)
    login_next.clear()
    resp = make_response(redirect("/"))
    clear_session_cookie(resp)
    return resp


@bp.route("/lang/<lang>")
@limiter.limit(lambda: f"{config.GET_RATE_MAX} per {config.GET_RATE_WINDOW} second")
def lang_switch(lang):
    if lang not in ("zh", "en"):
        abort(400)
    location = "/"
    referer = request.headers.get("Referer", "")
    if referer:
        ref = urllib.parse.urlparse(referer)
        location = ref.path + (("?" + ref.query) if ref.query else "")
        # 仅接受站内绝对路径：//evil.com 与 /\evil.com 都会被浏览器解析为站外地址
        if not location.startswith("/") or location[1:2] in ("/", "\\"):
            location = "/"
    resp = make_response(redirect(location))
    resp.set_cookie(LANG_COOKIE, value=lang, max_age=31536000, samesite="Lax", path="/")
    return resp


# ---------- POST ----------

@bp.route("/register", methods=["POST"])
@require_feature("open_register")
@limiter.limit(lambda: f"{config.REGISTER_RATE_MAX} per {config.REGISTER_RATE_WINDOW} second")
def register_post():
    lang = getattr(g, "lang", "zh")

    def _fail(error: str, status: int = 400):
        return render_template("auth/register.html", error=error,
                               password_register_open=feature_enabled("register_password"),
                               **_login_ctx(with_captcha=True)), status

    # 管理员关闭普通注册后，密码建号一律拒绝（已有账号仍可用密码登录）
    if not feature_enabled("register_password"):
        return _fail(t(lang, "err_register_password_disabled"), 403)

    # 服务条款同意勾选放在验证码之前：未勾选时不白白消耗一次性验证码
    if request.form.get("agree_terms") != "1":
        return _fail(t(lang, "err_agree_terms"))

    # 验证码先行校验（与登录一致）：一次性 token，成败即销毁，失败重新签发
    if feature_enabled("login_captcha"):
        from app.core import captcha
        if not captcha.verify_form(request.form, g.client_ip):
            return _fail(t(lang, "err_captcha"))

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    confirm = request.form.get("confirm", "")

    if not validate_username(username):
        if username.lower() in RESERVED_USERNAMES or is_admin_username(username):
            return _fail(t(lang, "err_username_reserved"))
        return _fail(t(lang, "err_username_invalid"))

    if password != confirm:
        return _fail(t(lang, "err_password_mismatch"))

    if not check_password_complexity(password):
        from app.core.config import get_password_requirements_description
        req_desc = get_password_requirements_description(lang)
        return _fail(t(lang, "err_password_weak", req=req_desc))

    salt = generate_salt()
    hashed = hash_password(password, salt)
    if not register_user(username, {"salt": salt, "hash": hashed}):
        return _fail(t(lang, "err_username_taken"))

    # IP 风险体系：可疑 IP 的后续注册静默打风控标（不阻断、不提示，避免打草惊蛇）
    from app.core import captcha_risk
    captcha_risk.on_register(g.client_ip, username)

    token = create_session(username)
    # 注册发生在会话建立之前，请求钩子拿不到用户名，这里显式记审计日志
    audit.record(username, "注册账号", g.client_ip, "POST", "/register")
    # 注册后回跳到发起登录的站内页面，默认进入工作台首页
    resp = make_response(redirect(login_next.consume()))
    set_session_cookie(resp, token)
    return resp


@bp.route("/login", methods=["POST"])
@limiter.limit(lambda: f"{config.RATE_MAX} per {config.RATE_WINDOW} second")
def login_post():
    lang = getattr(g, "lang", "zh")
    # 验证码先行校验：一次性 token，无论成败即销毁（防重放），失败重新签发
    if feature_enabled("login_captcha"):
        from app.core import captcha
        if not captcha.verify_form(request.form, g.client_ip):
            return render_template("auth/login.html", error=t(lang, "err_captcha"),
                                   **_login_ctx(with_captcha=True)), 400

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")

    if len(password) > config.PW_MAX_LENGTH:
        return render_template("auth/login.html", error=t(lang, "err_login_failed"),
                               **_login_ctx(with_captcha=True)), 401

    user = get_user(username)

    salt = user.get("salt") if isinstance(user, dict) else None
    hashed = user.get("hash") if isinstance(user, dict) else None
    if not salt or not hashed or not isinstance(salt, str) or not isinstance(hashed, str):
        salt, hashed = None, None
    if salt is None or not verify_password(password, salt, hashed):
        return render_template("auth/login.html", error=t(lang, "err_login_failed"),
                               **_login_ctx(with_captcha=True)), 401

    # 已开启 TOTP 双因素认证：先写入待验证标记，转到第二因素校验页
    from app.apps.twofa import service as twofa_service
    if twofa_service.is_required(username):
        import time as _time
        session[PENDING_2FA_KEY] = {"u": username, "t": _time.time()}
        return redirect("/login/2fa")

    token = create_session(username)
    # 登录发生在会话建立之前，请求钩子拿不到用户名，这里显式记审计日志
    audit.record(username, "登录", g.client_ip, "POST", "/login")
    # 登录后回跳到发起登录的站内页面，默认进入工作台首页
    resp = make_response(redirect(login_next.consume()))
    set_session_cookie(resp, token)
    return resp