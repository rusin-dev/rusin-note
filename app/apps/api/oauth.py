"""第三方账号接口：绑定状态查询与解绑（SPA 设置页）。

授权发起与回调必须整页跳转（Provider 只认浏览器重定向），因此走
``app/apps/oauth/flow.py`` 的 ``/oauth/<provider>``，这里只提供 SPA 需要的
JSON 能力：

- ``GET  /auth/oauth/accounts``              可绑定的 Provider + 已绑定账号
- ``POST /auth/oauth/<provider>/unlink``     解绑（CSRF + 登录态校验）
"""
from __future__ import annotations

from flask import Blueprint, g

from app.core import audit, config
from app.core.extensions import limiter
from app.core.store import get_user
from app.apps.api import bp, fail, login_required, msg, ok
from app.apps.oauth import service

# 解绑前置校验用：没有密码且只剩一条绑定时不允许解绑，否则账号将永久失联
_ASSERT_PASSWORD_KEY = "err_oauth_unlink_needs_password"


@bp.route("/auth/oauth/accounts")
@limiter.limit(lambda: f"{config.GET_RATE_MAX} per {config.GET_RATE_WINDOW} second")
@login_required
def oauth_accounts():
    username = g.current_user
    providers = []
    for item in service.available_providers():
        key = item["key"]
        providers.append({
            "key": key,
            "label": item["label"],
            # 绑定需要已登录态，故前端用带 link=1 的同一入口
            "start_url": f"/oauth/{key}",
            "link_url": f"/oauth/{key}?link=1",
            "redirect_path": service.redirect_path(key),
        })
    return ok({"providers": providers, "accounts": service.get_user_accounts(username)})


@bp.route("/auth/oauth/<provider>/unlink", methods=["POST"])
@limiter.limit(lambda: f"{config.RATE_MAX} per {config.RATE_WINDOW} second")
@login_required
def oauth_unlink(provider: str):
    username = g.current_user
    if provider not in service.PROVIDERS:
        return fail("Not Found", 404, "not_found")

    user = get_user(username) or {}
    bindings = service.get_user_accounts(username)
    if not user.get("hash") and len(bindings) <= 1:
        # oauth_only 账号：解绑最后一个凭据会把自己锁在门外
        return fail(msg(_ASSERT_PASSWORD_KEY), 409, "password_required")

    if not service.unlink_account(provider, username):
        return fail(msg("err_oauth_taken"), 404, "not_linked")

    audit.record(username, "解绑第三方账号", getattr(g, "client_ip", ""),
                 "POST", f"/api/v1/auth/oauth/{provider}/unlink")
    return ok({"unlinked": provider})
