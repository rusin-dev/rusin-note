"""第三方登录流程路由（SPA 与旧版 Jinja UI 共用）。

路由
----
- ``GET /oauth/<provider>``：发起授权（``?link=1`` 为已登录用户绑定账号，
  ``?next=/notes`` 指定登录成功后的回跳路径）；
- ``GET /oauth/<provider>/callback``：默认回调；
- ``GET /auth/cpoauth/v1/callback``：CP OAuth 控制台登记的回调地址。

两种 UI 共用同一套流程与同一个 Flask 会话（state 存在签名 Session 里），
区别只在流程结束后的落点：旧版回 Jinja 页面，SPA 回前端路由。故本模块
**在两种模式下都注册**（旧版 oauth 蓝图里的绑定管理页仍只在旧版注册）。

安全要点
--------
- state 一次性、与会话绑定、限时（``SECURITY_CHALLENGE_TTL``）；
- 绑定模式额外把发起时的用户名写进 state，回调时要求与当前登录用户一致，
  避免「A 发起绑定、期间切换成 B、最终绑到 B 账号」；
- 回调地址一律由 ``site_base_url`` 推导（或显式配置），绝不用请求 Host。
"""
from __future__ import annotations

import os
import secrets
import time
import urllib.error
import urllib.parse

from flask import Blueprint, abort, g, redirect, request, session, url_for

from app.core import audit, config, login_next
from app.core.auth import create_session, set_session_cookie
from app.core.extensions import limiter
from app.core.feature_flags import feature_enabled
from app.core.logger import create_logger
from app.core.middleware import get_current_user
from app.apps.oauth import service

bp = Blueprint("oauth_flow", __name__)

logger = create_logger("oauth")

# Flask 签名会话中的 OAuth state 存储键（与旧版 views 共用同一键，便于混用）
_STATE_KEY = "oauth_state"


def legacy_ui() -> bool:
    """当前是否运行旧版 Jinja UI（决定流程结束后的落点）。"""
    return os.environ.get("RUSIN_LEGACY_UI", "").strip().lower() in ("1", "true", "yes")


# ---------- 守卫 ----------
def _guard_provider(provider: str) -> None:
    """Provider 合法性 + 总开关 + 功能开关 + 凭据 + 站点地址，任一不满足即 404。"""
    if not service.is_globally_enabled():
        abort(404)
    if provider not in service.PROVIDERS:
        abort(404)
    if not feature_enabled(service.feature_key(provider)):
        abort(404)
    if not service.is_configured(provider):
        abort(404)
    # 回调地址必须可静态确定：否则会由 Host 头推导，可被伪造
    if not service.redirect_uri(provider):
        abort(404)


# ---------- 落点 ----------
def _cap_ok() -> bool:
    """第三方登录发起前的人机验证。

    Cap 的 token 是一次性的，放进 URL 会被访问日志与 Referer 带走，所以发起授权
    改为表单 POST 携带 ``cap-token``：GET 永远拿不到 token，一律判为未通过。
    """
    from app.core import cap

    if not cap.required():
        return True
    if request.method != "POST":
        return False
    return cap.verify(cap.token_from(request.form))


def _login_error(key: str):
    """登录阶段失败：回登录页并携带错误文案 key。"""
    if legacy_ui():
        return redirect(url_for("auth.login_get", oauth_error=key))
    return redirect("/login?" + urllib.parse.urlencode({"oauth_error": key}))


def _link_saved(value: str, username: str):
    """绑定成功：回「账号与安全」页。"""
    if legacy_ui():
        return redirect(url_for("oauth.manage_get", username=username, saved=value))
    return redirect("/settings?" + urllib.parse.urlencode({"oauth": value}))


def _link_error(key: str, username: str):
    """绑定失败：回「账号与安全」页并携带错误文案 key。"""
    if legacy_ui():
        return redirect(url_for("oauth.manage_get", username=username, error=key))
    return redirect("/settings?" + urllib.parse.urlencode({"oauth_error": key}))


# ---------- 发起授权 ----------
@bp.route("/oauth/<provider>", methods=["GET", "POST"])
@limiter.limit(lambda: f"{config.GET_RATE_MAX} per {config.GET_RATE_WINDOW} second")
def start(provider):
    _guard_provider(provider)

    link_mode = request.args.get("link") == "1" or request.form.get("link") == "1"
    username = get_current_user()
    if link_mode and not username:
        # 绑定必须先登录：带上带查询串的站内路径，登录后原地回到绑定入口
        here = request.path
        raw_query = request.query_string.decode("utf-8", "replace")
        if raw_query:
            here = f"{here}?{raw_query}"
        return redirect("/login?" + urllib.parse.urlencode({"next": here}))

    # 登录/注册侧的第三方登录：先过 Cap 人机验证，通过后才跳授权页（避免拿本站
    # 作为开放重定向跳板刷 Provider 配额）。已登录的绑定流程不再重复验证——会话
    # 本身已经证明了用户，多一道无意义门槛只会让设置页变难用。
    if not link_mode and not _cap_ok():
        return _login_error("err_oauth_captcha")

    state = secrets.token_urlsafe(24)

    verifier = challenge = None
    if service.PROVIDERS[provider].get("pkce"):
        verifier, challenge = service.make_pkce()

    session[_STATE_KEY] = {
        "state": state,
        "provider": provider,
        "link": link_mode,
        # 绑定模式记下发起人，回调时校验，防止中途换号导致绑错账号
        "username": username if link_mode else "",
        "verifier": verifier,
        "t": time.time(),
    }
    # 登录成功后的回跳（仅登录模式）：只接受站内绝对路径
    next_path = request.values.get("next", "")
    if next_path and not link_mode:
        login_next.remember(next_path)

    return redirect(service.build_authorize_url(
        provider, service.redirect_uri(provider), state, challenge))


# ---------- 回调 ----------
def _handle_callback(provider: str):
    _guard_provider(provider)

    if request.args.get("error"):
        session.pop(_STATE_KEY, None)
        return _login_error("err_oauth_denied")

    stored = session.pop(_STATE_KEY, None)
    state = request.args.get("state", "")
    # 定长比较用 bytes：str 版本遇到非 ASCII 会抛 TypeError（可被用来刷 500）
    same_state = (isinstance(stored, dict) and bool(state)
                  and secrets.compare_digest(
                      str(stored.get("state") or "").encode("utf-8"),
                      state.encode("utf-8", "replace")))
    if (not isinstance(stored, dict) or stored.get("provider") != provider
            or not same_state):
        return _login_error("err_oauth_state")
    if not isinstance(stored.get("t"), (int, float)) or \
            time.time() - stored["t"] > config.SECURITY_CHALLENGE_TTL:
        return _login_error("err_oauth_state")

    code = request.args.get("code", "")
    if not code:
        return _login_error("err_oauth_failed")

    try:
        token = service.exchange_code(provider, code, service.redirect_uri(provider),
                                      stored.get("verifier"))
        profile = service.fetch_profile(provider, token)
    except Exception as e:  # noqa: BLE001 - 统一降级为用户可见错误
        # HTTPError 只有一句「HTTP Error 403」，排障时无法区分是令牌端点还是
        # userinfo、 Provider 到底回了什么，这里附带状态码与响应片段（不记请求体/密钥）。
        detail = ""
        if isinstance(e, urllib.error.HTTPError):
            try:
                detail = " | 响应: " + e.read(300).decode("utf-8", "replace")
            except Exception:  # noqa: BLE001 - 响应体不可读时不影响主流程
                pass
        logger.error(f"[错误] OAuth 流程失败（provider={provider}）: "
                     f"{type(e).__name__}: {e}{detail}")
        return _login_error("err_oauth_failed")

    uid = profile.get("uid")
    if not uid:
        logger.error(f"[错误] OAuth 未返回账号标识（provider={provider}）")
        return _login_error("err_oauth_failed")

    # ---------- 绑定模式 ----------
    if stored.get("link"):
        username = get_current_user()
        if not username:
            return redirect("/login")
        if stored.get("username") and stored["username"] != username:
            return _link_error("err_oauth_state", username)
        # 同一 Provider 已绑定另一个账号：要求先解绑（不静默覆盖）
        binding = service.get_user_binding(provider, username)
        if binding and binding.get("uid") != uid:
            return _link_error("err_oauth_already_linked", username)
        if not service.link_account(provider, uid, username, profile.get("display", "")):
            return _link_error("err_oauth_taken", username)
        audit.record(username, "绑定第三方账号", getattr(g, "client_ip", ""),
                     "GET", f"/oauth/{provider}/callback")
        return _link_saved("linked", username)

    # ---------- 登录 / 自动注册 ----------
    account = service.get_account(provider, uid)
    username = account.get("username") if account else None
    if username:
        from app.core.store import get_user
        if get_user(username) is None:
            # 站内用户已被删除：绑定记录作废，走自动注册
            username = None
    if not username:
        if not (config.OAUTH_AUTO_REGISTER and feature_enabled("open_register")):
            return _login_error("err_oauth_no_account")
        username = service.register_oauth_user(provider, profile)
        if not username:
            return _login_error("err_oauth_failed")
        if not service.link_account(provider, uid, username, profile.get("display", "")):
            return _login_error("err_oauth_failed")
        # 自动注册未走注册表单、无勾选环节：在首页一次性提示「注册即视为同意条款」
        session["oauth_terms_notice"] = True

    # 与密码登录一致：已开启 TOTP 时转第二因素校验
    from app.apps.twofa import service as twofa_service
    if twofa_service.is_required(username):
        if not legacy_ui():
            # SPA 暂无 2FA 界面，明确拒绝而不是静默放行
            return _login_error("err_oauth_twofa")
        session["pending_2fa"] = {"u": username, "t": time.time()}
        return redirect("/login/2fa")

    token_value = create_session(username)
    audit.record(username, "第三方登录", getattr(g, "client_ip", ""),
                 "GET", f"/oauth/{provider}/callback")
    resp = redirect(login_next.consume())
    set_session_cookie(resp, token_value)
    return resp


@bp.route("/oauth/<provider>/callback")
@limiter.limit(lambda: f"{config.GET_RATE_MAX} per {config.GET_RATE_WINDOW} second")
def callback(provider):
    return _handle_callback(provider)


@bp.route("/auth/cpoauth/v1/callback")
@limiter.limit(lambda: f"{config.GET_RATE_MAX} per {config.GET_RATE_WINDOW} second")
def callback_cpoauth():
    """CP OAuth 控制台登记的固定回调地址（与上面等价，路径不可变）。"""
    return _handle_callback("cpoauth")
