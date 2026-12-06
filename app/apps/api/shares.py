"""分享链接接口：创建/撤销/列表，以及公开访问（含可编辑分享的保存）。

公开访问不加登录校验（分享链接本身即凭据），但仍受全站 IP 限流约束；
写入路径复用 ``write_note``，因此「可编辑分享」保存后所有者笔记同步更新，
并保留级联清理语义。
"""
from __future__ import annotations

from flask import g

from app.core import config
from app.core.extensions import limiter
from app.core.feature_flags import feature_enabled
from app.core.notes import get_note_mtime, note_title, read_note, validate_note_id, write_note
from app.core.store import (
    create_share, delete_share, get_share, increment_share_views, list_user_shares,
)
from app.core.utils import render_markdown_html
from app.apps.api import bp, body, fail, login_required, msg, ok


def _limit_get():
    return f"{config.GET_RATE_MAX} per {config.GET_RATE_WINDOW} second"


def _limit_write():
    return f"{config.RATE_MAX} per {config.RATE_WINDOW} second"


def _share_row(token: str, meta: dict) -> dict:
    return {
        "token": token,
        "note_id": meta.get("note_id", ""),
        "editable": bool(meta.get("editable")),
        "views": int(meta.get("views") or 0),
        "created_at": meta.get("created_at") or 0,
        "url": f"/share/{token}",
    }


@bp.route("/shares")
@login_required
@limiter.limit(_limit_get)
def shares_list():
    if not feature_enabled("share_links"):
        return fail(msg("err_feature_disabled"), 403, "feature_disabled")
    username = g.current_user
    items = [_share_row(token, meta) for token, meta in list_user_shares(username)]
    items.sort(key=lambda r: r["created_at"] or 0, reverse=True)
    for item in items:
        item["title"] = note_title(username, item["note_id"])
        item["url_public"] = f"/share/{item['token']}"
    return ok({"items": items, "total": len(items)})


@bp.route("/shares", methods=["POST"])
@login_required
@limiter.limit(_limit_write)
def shares_create():
    if not feature_enabled("share_links"):
        return fail(msg("err_feature_disabled"), 403, "feature_disabled")
    username = g.current_user
    payload = body()
    note_id = str(payload.get("note_id", "")).strip()
    if not validate_note_id(note_id):
        return fail(msg("err_note_id_invalid"), 400, "note_id_invalid")
    if not read_note(username, note_id):
        return fail("笔记不存在或为空，无法分享", 400, "empty_note")

    # 同一笔记重复创建时复用既有链接（与旧版分享管理页行为一致）
    for token, meta in list_user_shares(username):
        if meta.get("note_id") == note_id and bool(meta.get("editable")) == bool(payload.get("editable")):
            return ok(_share_row(token, meta))

    token = create_share(username, note_id, bool(payload.get("editable")))
    if not token:
        return fail("创建分享链接失败", 500, "share_failed")
    meta = get_share(token) or {"note_id": note_id, "editable": bool(payload.get("editable"))}
    return ok(_share_row(token, meta), 201)


@bp.route("/shares/<token>", methods=["DELETE"])
@login_required
@limiter.limit(_limit_write)
def shares_revoke(token: str):
    if not feature_enabled("share_links"):
        return fail(msg("err_feature_disabled"), 403, "feature_disabled")
    username = g.current_user
    if not delete_share(username, token):
        return fail("分享链接不存在", 404, "not_found")
    return ok({"revoked": True, "token": token})


@bp.route("/public/<token>")
@limiter.limit(_limit_get)
def public_share(token: str):
    """公开分享内容：返回渲染后的 HTML 与是否可编辑。"""
    if not feature_enabled("share_links"):
        return fail(msg("err_feature_disabled"), 403, "feature_disabled")
    share = get_share(token)
    if not share:
        return fail("分享链接不存在或已失效", 404, "not_found")

    increment_share_views(token)
    owner = share.get("owner", "")
    note_id = share.get("note_id", "")
    content = read_note(owner, note_id)
    return ok({
        "token": token,
        "owner": owner,
        "note_id": note_id,
        "title": note_title(owner, note_id),
        "content": content,
        "html": render_markdown_html(content),
        "editable": bool(share.get("editable")),
        "mtime": get_note_mtime(owner, note_id) or 0,
    })


@bp.route("/public/<token>", methods=["PUT", "POST"])
@limiter.limit(_limit_get)
def public_share_save(token: str):
    if not feature_enabled("share_links"):
        return fail(msg("err_feature_disabled"), 403, "feature_disabled")
    share = get_share(token)
    if not share:
        return fail("分享链接不存在或已失效", 404, "not_found")
    if not share.get("editable"):
        return fail("该分享链接不可编辑", 403, "read_only")

    content = body().get("content", "")
    if not isinstance(content, str):
        return fail("content 必须是字符串", 400, "bad_content")
    if len(content.encode("utf-8")) > config.MAX_CONTENT_BYTES:
        return fail(msg("err_file_too_large", max=config.MAX_CONTENT_BYTES // 1024),
                    413, "note_too_large")

    if not write_note(share.get("owner", ""), share.get("note_id", ""), content):
        return fail("保存失败，请稍后重试", 500, "save_failed")
    return ok({"saved": True, "html": render_markdown_html(content)})
