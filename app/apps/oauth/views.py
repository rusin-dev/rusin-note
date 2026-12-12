"""第三方账号绑定管理（旧版 Jinja UI）：/user/<u>/oauth 与解绑。

发起授权与回调在 ``flow.py``（两种 UI 共用），这里只负责绑定管理页——
SPA 模式下同一能力由 ``/api/v1/auth/oauth/*`` + 设置页承担。
"""
from flask import Blueprint, abort, g, redirect, render_template, request, url_for

from app.core import config
from app.core.extensions import limiter
from app.core.i18n import t
from app.core.notes import validate_username_namespace
from app.apps.common.helpers import require_auth
from app.apps.oauth import service

bp = Blueprint("oauth", __name__)


def _render(username, error="", saved=""):
    return render_template(
        "oauth/manage.html",
        username=username,
        accounts=service.get_user_accounts(username),
        providers=service.available_providers(),
        error=error,
        saved=saved,
    )


@bp.route("/user/<username>/oauth", methods=["GET"])
@limiter.limit(lambda: f"{config.GET_RATE_MAX} per {config.GET_RATE_WINDOW} second")
def manage_get(username):
    if not validate_username_namespace(username):
        abort(400)
    require_auth(username)
    # 即使所有 Provider 都被停用/未配置，只要存在历史绑定也应能进入解绑
    if not service.available_providers() and not service.get_user_accounts(username):
        abort(404)
    lang = getattr(g, "lang", "zh")
    error = t(lang, request.args["error"]) if request.args.get("error") else ""
    return _render(username, error=error, saved=request.args.get("saved", ""))


@bp.route("/user/<username>/oauth/<provider>/unlink", methods=["POST"])
@limiter.limit(lambda: f"{config.RATE_MAX} per {config.RATE_WINDOW} second")
def unlink(username, provider):
    if not validate_username_namespace(username):
        abort(400)
    require_auth(username)
    if provider not in service.PROVIDERS:
        abort(404)
    service.unlink_account(provider, username)
    return redirect(url_for("oauth.manage_get", username=username, saved="unlinked"))
