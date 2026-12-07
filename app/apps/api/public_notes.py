"""公开笔记接口：匿名读取单篇公开笔记 + 公开列表（广场）。

与分享链接（``/api/v1/public/<token>``）的区别：公开笔记靠笔记自身的公开
状态，地址稳定为 ``/p/<owner>/<note_id>``（旧版 Jinja 页面同址），取消公开
立即 404；分享链接靠不可猜的 token 当凭据。两条路径都不要求登录，但同样
受全站 IP 限流约束，且只返回公开状态仍成立的内容。

列表按笔记修改时间倒序（公开时间只用于预排序截断），先把公开表按公开时间
倒序截断再逐篇读元数据，避免为一次列表把全部笔记读一遍。
"""
from __future__ import annotations

import re

from flask import request

from app.core import config
from app.core.extensions import limiter
from app.core.feature_flags import feature_enabled
from app.core.notes import (
    get_note_mtime,
    note_title,
    read_note,
    validate_note_id,
    validate_username_namespace,
)
from app.core.utils import render_markdown_html
from app.core.visibility import get_published_at, is_note_public, public_note_entries
from app.apps.api import bp, fail, msg, ok

# 列表一次最多返回多少篇（扫描上限见 visibility.public_note_entries）
PUBLIC_LIST_MAX = 60
PUBLIC_LIST_DEFAULT = 30
PUBLIC_EXCERPT_CHARS = 140

_FENCE_RE = re.compile(r"```.*?```", re.S)
_IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_LINK_RE = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_LINE_PREFIX_RE = re.compile(r"^[#>\s*\-+]+", re.M)
_INLINE_MARK_RE = re.compile(r"[`*_~]")


def _limit_get():
    return f"{config.GET_RATE_MAX} per {config.GET_RATE_WINDOW} second"


def _excerpt(content: str) -> str:
    """把 Markdown 正文压成一行纯文本摘要（不渲染 HTML，避免二次清洗）。"""
    text = _FENCE_RE.sub(" ", content)
    text = _IMAGE_RE.sub(" ", text)
    text = _LINK_RE.sub(r"\1", text)
    text = _LINE_PREFIX_RE.sub("", text)
    text = _INLINE_MARK_RE.sub("", text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= PUBLIC_EXCERPT_CHARS:
        return text
    return text[:PUBLIC_EXCERPT_CHARS] + "…"


def _not_found():
    # 未公开、已删除、命名空间非法一律同一个 404：不泄漏「这篇笔记存在」
    return fail("Not Found", 404, "not_found")


@bp.route("/public/notes")
@limiter.limit(_limit_get)
def public_notes_list():
    """公开笔记广场：最近公开且仍在的笔记（按修改时间倒序）。"""
    if not feature_enabled("public_notes"):
        return fail(msg("err_feature_disabled"), 403, "feature_disabled")
    try:
        limit = int(request.args.get("limit") or PUBLIC_LIST_DEFAULT)
    except (TypeError, ValueError):
        limit = PUBLIC_LIST_DEFAULT
    limit = max(1, min(limit, PUBLIC_LIST_MAX))

    items = []
    for username, note_id, published_at in public_note_entries():
        if len(items) >= limit:
            break
        if not validate_username_namespace(username) or not validate_note_id(note_id):
            continue
        mtime = get_note_mtime(username, note_id)
        if mtime is None:
            # 条目还在但笔记已被删除（其它实例的删除尚未同步到本进程）
            continue
        content = read_note(username, note_id)
        if not content:
            continue
        items.append({
            "owner": username,
            "id": note_id,
            "title": note_title(username, note_id) or note_id,
            "excerpt": _excerpt(content),
            "mtime": mtime,
            "published_at": published_at,
            "url": f"/p/{username}/{note_id}",
        })

    items.sort(key=lambda row: row["mtime"], reverse=True)
    return ok({"items": items, "total": len(items)})


@bp.route("/public/notes/<username>/<note_id>")
@limiter.limit(_limit_get)
def public_note_detail(username: str, note_id: str):
    """匿名读取单篇公开笔记（未登录即可访问）。"""
    if not feature_enabled("public_notes"):
        return fail(msg("err_feature_disabled"), 403, "feature_disabled")
    if not validate_username_namespace(username) or not validate_note_id(note_id):
        return _not_found()
    if not is_note_public(username, note_id):
        return _not_found()
    content = read_note(username, note_id)
    if not content:
        # 公开状态与空内容不一致（极端竞态）：按不存在处理，并顺手清理条目
        return _not_found()
    return ok({
        "owner": username,
        "id": note_id,
        "title": note_title(username, note_id) or note_id,
        "content": content,
        "html": render_markdown_html(content),
        "mtime": get_note_mtime(username, note_id) or 0,
        "published_at": get_published_at(username, note_id),
        "url": f"/p/{username}/{note_id}",
    })
