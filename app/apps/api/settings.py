"""偏好与站内通知接口。

界面主题偏好仍在浏览器 Cookie（与旧版一致，见前端 ``useTheme``）；服务端只
持久化「简洁模式」这类跨设备偏好，避免主题选择产生一次额外写盘。
"""
from __future__ import annotations

from flask import g

from app.core import config
from app.core.extensions import limiter
from app.core.prefs import get_simple_mode, set_simple_mode
from app.apps.api import bp, body, fail, login_required, msg, ok
from app.apps.notifications import service as notifications


def _limit_get():
    return f"{config.GET_RATE_MAX} per {config.GET_RATE_WINDOW} second"


def _limit_write():
    return f"{config.RATE_MAX} per {config.RATE_WINDOW} second"


@bp.route("/settings")
@login_required
@limiter.limit(_limit_get)
def settings_get():
    username = g.current_user
    from app.core.store import get_user

    user = get_user(username) or {}
    return ok({
        "username": username,
        "simple_mode": get_simple_mode(username),
        "has_password": bool(user.get("hash")),
        "limits": {
            "max_note_size_kb": config.MAX_CONTENT_BYTES // 1024,
            "max_image_size_kb": config.MAX_IMAGE_SIZE_KB,
            "max_attachment_size_kb": config.MAX_ATTACHMENT_SIZE_KB,
            "max_attachment_total_kb": config.MAX_ATTACHMENT_TOTAL_KB,
            "max_image_total_kb": config.MAX_IMAGE_TOTAL_KB,
            "benben_max_length": config.BENBEN_MAX_LENGTH,
        },
    })


@bp.route("/settings", methods=["PUT", "POST"])
@login_required
@limiter.limit(_limit_write)
def settings_update():
    payload = body()
    username = g.current_user
    changed = {}
    if "simple_mode" in payload:
        enabled = bool(payload.get("simple_mode"))
        if not set_simple_mode(username, enabled):
            return fail(msg("err_settings_save_failed"), 500, "save_failed")
        changed["simple_mode"] = enabled
    if not changed:
        return fail("没有需要更新的字段", 400, "no_fields")
    return ok(changed)


@bp.route("/disclaimer")
@limiter.limit(_limit_get)
def disclaimer():
    """免责声明与服务协议（注册页链接、页脚入口）。

    与旧版 ``/disclaimer`` 同源：读 ``docs/Disclaimer(.md/-en.md)`` 并用同一套
    bleach 白名单渲染，前端只负责展示，不自行解析 Markdown。
    """
    from app.core.utils import read_disclaimer

    return ok({"html": read_disclaimer(getattr(g, "lang", "zh"))})


@bp.route("/notifications")
@login_required
@limiter.limit(_limit_get)
def notifications_list():
    username = g.current_user
    items = notifications.list_for_user(username)
    items.sort(key=lambda item: item.get("created_at") or item.get("time") or 0,
               reverse=True)
    return ok({
        "items": items,
        "unread": notifications.unread_count(username),
    })


@bp.route("/notifications/unread")
@login_required
@limiter.limit(_limit_get)
def notifications_unread():
    """轻量未读数：侧栏铃铛红点用，避免拉取完整通知列表。"""
    return ok({"unread": notifications.unread_count(g.current_user)})


@bp.route("/notifications/read", methods=["POST"])
@login_required
@limiter.limit(_limit_write)
def notifications_read():
    username = g.current_user
    payload = body()
    if payload.get("all"):
        notifications.mark_all_read(username)
    else:
        notification_id = str(payload.get("id", ""))
        if not notification_id:
            return fail("缺少通知 ID", 400, "missing_id")
        notifications.mark_read(username, notification_id)
    return ok({"unread": notifications.unread_count(username)})
