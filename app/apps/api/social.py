"""社区接口（犇犇动态）：读取分页与发布。

发布校验顺序与旧版一致：空内容 → 超长 → 冷却中 → 写入 → 记冷却；发布失败
不记冷却，避免「写盘失败却被冷却拦住」。
"""
from __future__ import annotations

from flask import g, request

from app.core import config
from app.core.extensions import limiter
from app.core.feature_flags import feature_enabled
from app.core.middleware import get_client_ip
from app.core.store import (
    add_benben_post, count_benben_posts, get_benben_cooldown, get_benben_posts,
    mark_benben_post,
)
from app.core.utils import format_note_time, render_markdown_html
from app.apps.api import bp, body, fail, login_required, msg, ok


def _limit_get():
    return f"{config.GET_RATE_MAX} per {config.GET_RATE_WINDOW} second"


def _limit_write():
    return f"{config.RATE_MAX} per {config.RATE_WINDOW} second"


def _post_payload(post: dict) -> dict:
    ts = post.get("time", 0)
    content = post.get("content", "")
    return {
        "username": post.get("username", ""),
        "time": ts,
        "time_text": format_note_time(ts) if isinstance(ts, (int, float)) and ts > 0 else "",
        "content": content,
        "html": render_markdown_html(content),
    }


@bp.route("/benben")
@limiter.limit(_limit_get)
def benben_list():
    if not feature_enabled("benben"):
        return fail(msg("err_feature_disabled"), 403, "feature_disabled")
    try:
        page = max(1, int(request.args.get("page", "1")))
    except ValueError:
        page = 1
    posts, has_more = get_benben_posts(page, config.BENBEN_PAGE_SIZE)
    return ok({
        "items": [_post_payload(p) for p in posts if isinstance(p, dict)],
        "page": page,
        "has_more": bool(has_more),
        "total": count_benben_posts(),
        "max_length": config.BENBEN_MAX_LENGTH,
        "current_user": getattr(g, "current_user", None),
    })


@bp.route("/benben", methods=["POST"])
@login_required
@limiter.limit(_limit_write)
def benben_post():
    if not feature_enabled("benben"):
        return fail(msg("err_feature_disabled"), 403, "feature_disabled")
    username = g.current_user
    content = str(body().get("content", "")).strip()

    if not content:
        return fail(msg("err_benben_empty"), 400, "benben_empty")
    if len(content) > config.BENBEN_MAX_LENGTH:
        return fail(msg("err_benben_too_long", max=config.BENBEN_MAX_LENGTH),
                    400, "benben_too_long")
    remaining = get_benben_cooldown(username)
    if remaining > 0:
        return fail(msg("err_benben_cooldown", sec=int(remaining) + 1),
                    429, "benben_cooldown")
    if not add_benben_post(username, content, get_client_ip()):
        return fail(msg("err_settings_save_failed"), 500, "save_failed")
    mark_benben_post(username)
    return ok({"posted": True, "content": content}, 201)
