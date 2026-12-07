"""笔记（剪贴板）接口：列表、创建、读取、保存、删除、置顶、Markdown 渲染。

写路径全部复用 ``app/core/notes.write_note``；因此「空内容即删除」「级联清理
分享链接」「标签/文件夹同步」等既有语义与旧版一致，接口层不重复实现。
"""
from __future__ import annotations

import time

from flask import g, request

from app.core import config
from app.core.folders import (
    get_note_folder, get_user_note_folders, parse_folder_input, set_note_folder,
)
from app.core.notes import (
    generate_unique_note_id, get_note_mtime, list_user_notes_detailed, note_exists,
    note_title, read_note, search_user_notes, validate_note_id, write_note,
)
from app.core.pins import get_user_pins, toggle_note_pin
from app.core.tags import (
    get_note_tags, get_user_note_tags, parse_tag_input, set_note_tags,
)
from app.core.utils import render_markdown_html
from app.core.visibility import get_user_public_notes, is_note_public, set_note_public
from app.core.extensions import limiter
from app.apps.api import bp, body, fail, login_required, msg, ok


def _limit_get():
    return f"{config.GET_RATE_MAX} per {config.GET_RATE_WINDOW} second"


def _limit_save():
    return f"{config.SAVE_RATE_MAX} per {config.SAVE_RATE_WINDOW} second"


def _limit_write():
    return f"{config.RATE_MAX} per {config.RATE_WINDOW} second"


def _note_row(username: str, note_id: str, mtime: float | None, size: int | None,
              title: str | None, tags_map: dict, pins_map: dict, folders_map: dict,
              public: bool = False) -> dict:
    pinned_at = pins_map.get(note_id)
    return {
        "id": note_id,
        "title": title or "",
        "mtime": mtime or 0,
        "size": size or 0,
        "tags": tags_map.get(note_id, []),
        "folder": folders_map.get(note_id, ""),
        "pinned": pinned_at is not None,
        "pinned_at": pinned_at or 0,
        "public": bool(public),
    }


def _sorted_rows(rows: list[dict]) -> list[dict]:
    """置顶优先（按置顶时间倒序），其余按修改时间倒序 —— 与旧版列表页一致。"""
    return sorted(rows, key=lambda r: (1 if r["pinned"] else 0,
                                       r["pinned_at"] if r["pinned"] else r["mtime"]),
                  reverse=True)


@bp.route("/notes")
@login_required
@limiter.limit(_limit_get)
def notes_list():
    username = g.current_user
    q = (request.args.get("q") or "").strip()[:64]

    tags_map = get_user_note_tags(username)
    pins_map = get_user_pins(username)
    folders_map = get_user_note_folders(username)
    public_map = get_user_public_notes(username)

    if q:
        hits = search_user_notes(username, q)
        rows = [
            _note_row(username, h["id"], h.get("mtime"), h.get("size"),
                      h.get("title"), tags_map, pins_map, folders_map,
                      public=h["id"] in public_map)
            for h in hits
        ]
    else:
        detailed = list_user_notes_detailed(username)
        rows = [
            _note_row(username, row["id"], row.get("mtime"), row.get("size"),
                      row.get("title"), tags_map, pins_map, folders_map,
                      public=row["id"] in public_map)
            for row in detailed
        ]

    all_tags: dict[str, int] = {}
    for tags in tags_map.values():
        for tag in tags:
            all_tags[tag] = all_tags.get(tag, 0) + 1

    return ok({
        "items": _sorted_rows(rows),
        "total": len(rows),
        "tags": [{"name": k, "count": v} for k, v in sorted(all_tags.items())],
        "folders": sorted({f for f in folders_map.values() if f}),
        "query": q,
    })


@bp.route("/notes", methods=["POST"])
@login_required
@limiter.limit(_limit_write)
def notes_create():
    """生成一个新笔记 ID（不落盘）。

    与旧版 ``/user/<u>/new`` 相同：先给出唯一 ID 打开编辑器，首次保存时才真正
    写入文件；空内容保存等价于删除，因此不会留下空笔记。
    """
    username = g.current_user
    note_id = generate_unique_note_id(username)
    return ok({"id": note_id, "exists": False, "content": ""}, 201)


@bp.route("/notes/<note_id>")
@login_required
@limiter.limit(_limit_get)
def notes_get(note_id: str):
    if not validate_note_id(note_id):
        return fail(msg("err_note_id_invalid"), 400, "note_id_invalid")
    username = g.current_user
    exists = note_exists(username, note_id)
    content = read_note(username, note_id) if exists else ""
    html = render_markdown_html(content, ref_namespace=username,
                                ref_url_prefix=f"/user/{username}") if content else ""
    return ok({
        "id": note_id,
        "exists": exists,
        "content": content,
        "html": html,
        "title": note_title(username, note_id) if exists else "",
        "mtime": get_note_mtime(username, note_id) or 0,
        "tags": get_note_tags(username, note_id),
        "folder": get_note_folder(username, note_id),
        "pinned": note_id in get_user_pins(username),
        "public": is_note_public(username, note_id),
    })


@bp.route("/notes/<note_id>", methods=["PUT", "POST"])
@login_required
@limiter.limit(_limit_save)
def notes_save(note_id: str):
    if not validate_note_id(note_id):
        return fail(msg("err_note_id_invalid"), 400, "note_id_invalid")
    username = g.current_user
    payload = body()
    content = payload.get("content", "")
    if not isinstance(content, str):
        return fail("content 必须是字符串", 400, "bad_content")

    if len(content.encode("utf-8")) > config.MAX_CONTENT_BYTES:
        return fail(msg("err_file_too_large", max=config.MAX_CONTENT_BYTES // 1024),
                    413, "note_too_large")

    from app.core.feature_flags import feature_enabled
    if content and feature_enabled("note_attachments"):
        from app.apps.attachments.service import note_attachment_quota_ok
        if not note_attachment_quota_ok(username, content):
            return fail(msg("err_attachment_note_quota",
                            total=config.MAX_ATTACHMENT_PER_NOTE_KB), 400,
                        "note_attachment_quota")

    if not write_note(username, note_id, content):
        return fail("保存失败，请稍后重试", 500, "save_failed")

    remaining = bool(content)
    if remaining:
        if feature_enabled("note_tags") and "tags" in payload:
            raw = payload.get("tags")
            tags = raw if isinstance(raw, list) else parse_tag_input(str(raw or ""))
            set_note_tags(username, note_id, [str(x) for x in tags][:config.MAX_NOTE_TAGS])
        if feature_enabled("note_folders") and "folder" in payload:
            set_note_folder(username, note_id,
                            parse_folder_input(str(payload.get("folder") or "")))

    return ok({
        "id": note_id,
        "exists": remaining,
        "mtime": get_note_mtime(username, note_id) or time.time(),
        "size": len(content.encode("utf-8")),
        "title": note_title(username, note_id) if remaining else "",
        "tags": get_note_tags(username, note_id),
        "folder": get_note_folder(username, note_id),
        # 空内容保存等价于删除，write_note 已顺手清掉公开条目
        "public": is_note_public(username, note_id) if remaining else False,
    })


@bp.route("/notes/<note_id>/publish", methods=["POST"])
@login_required
@limiter.limit(_limit_write)
def notes_publish(note_id: str):
    """公开 / 取消公开单篇笔记（匿名访客随后可通过 /p/<user>/<id> 阅读）。

    公开是幂等的：重复公开不会刷新公开时间（列表排序稳定）；取消公开立即
    让公开页与公开列表都失效。空笔记不可公开 —— 公开页必须有内容，
    且空内容在 write_note 语义里等价于「已删除」。
    """
    from app.core.feature_flags import feature_enabled

    if not feature_enabled("public_notes"):
        return fail(msg("err_feature_disabled"), 403, "feature_disabled")
    if not validate_note_id(note_id):
        return fail(msg("err_note_id_invalid"), 400, "note_id_invalid")
    username = g.current_user
    if not note_exists(username, note_id):
        return fail("笔记不存在", 404, "not_found")

    payload = body()
    want = payload.get("public", True)
    if not isinstance(want, bool):
        want = str(want).strip().lower() in ("1", "true", "yes", "on")

    if want and not read_note(username, note_id):
        return fail("空笔记无法公开，请先保存内容", 400, "empty_note")
    if not set_note_public(username, note_id, want):
        return fail("操作失败，请稍后重试", 500, "publish_failed")

    return ok({
        "id": note_id,
        "public": want,
        "url": f"/p/{username}/{note_id}" if want else "",
    })


@bp.route("/notes/<note_id>", methods=["DELETE"])
@login_required
@limiter.limit(_limit_write)
def notes_delete(note_id: str):
    if not validate_note_id(note_id):
        return fail(msg("err_note_id_invalid"), 400, "note_id_invalid")
    username = g.current_user
    if not note_exists(username, note_id):
        return fail("笔记不存在", 404, "not_found")
    if not write_note(username, note_id, ""):
        return fail("删除失败，请稍后重试", 500, "delete_failed")
    return ok({"deleted": True, "id": note_id})


@bp.route("/notes/<note_id>/pin", methods=["POST"])
@login_required
@limiter.limit(_limit_write)
def notes_pin(note_id: str):
    from app.core.feature_flags import feature_enabled

    if not feature_enabled("note_pins"):
        return fail(msg("err_feature_disabled"), 403, "feature_disabled")
    if not validate_note_id(note_id):
        return fail(msg("err_note_id_invalid"), 400, "note_id_invalid")
    username = g.current_user
    if not note_exists(username, note_id):
        return fail("笔记不存在", 404, "not_found")
    toggle_note_pin(username, note_id)
    pinned = note_id in get_user_pins(username)
    return ok({"id": note_id, "pinned": pinned})


@bp.route("/markdown/render", methods=["POST"])
@login_required
@limiter.limit(_limit_save)
def markdown_render():
    """编辑器实时预览：服务端渲染，复用同一套 bleach 清洗与 Pygments 着色。"""
    payload = body()
    content = payload.get("content", "")
    if not isinstance(content, str):
        return fail("content 必须是字符串", 400, "bad_content")
    if len(content.encode("utf-8")) > config.MAX_CONTENT_BYTES:
        return fail(msg("err_file_too_large", max=config.MAX_CONTENT_BYTES // 1024),
                    413, "note_too_large")
    username = g.current_user
    return ok({
        "html": render_markdown_html(content, ref_namespace=username,
                                     ref_url_prefix=f"/user/{username}"),
    })


@bp.route("/overview")
@login_required
@limiter.limit(_limit_get)
def overview():
    """工作台数据：统计、最近修改、近一年更新热力图。"""
    username = g.current_user
    rows = list_user_notes_detailed(username)
    pins_map = get_user_pins(username)
    folders_map = get_user_note_folders(username)
    tags_map = get_user_note_tags(username)
    public_map = get_user_public_notes(username)

    rows_sorted = sorted(rows, key=lambda r: r.get("mtime") or 0, reverse=True)
    recent = [
        _note_row(username, r["id"], r.get("mtime"), r.get("size"), r.get("title"),
                  tags_map, pins_map, folders_map, public=r["id"] in public_map)
        for r in rows_sorted[:6]
    ]

    now = time.time()
    day = 86400
    heatmap: dict[str, int] = {}
    for row in rows:
        mtime = row.get("mtime") or 0
        if now - mtime > 365 * day:
            continue
        key = time.strftime("%Y-%m-%d", time.localtime(mtime))
        heatmap[key] = heatmap.get(key, 0) + 1

    total_size = sum(r.get("size") or 0 for r in rows)
    return ok({
        "greeting_user": username,
        "note_count": len(rows),
        "total_size": total_size,
        "pinned_count": sum(1 for r in rows if r["id"] in pins_map),
        "folders_count": len({f for f in folders_map.values() if f}),
        "tags_count": len({tag for tags in tags_map.values() for tag in tags}),
        "recent": recent,
        "heatmap": heatmap,
        "stats": _global_stats(),
    })


def _global_stats() -> dict:
    from app.core.notes import get_stats

    try:
        public_count, public_size, private_count, private_size, users, benben = get_stats()
    except Exception:
        public_count = private_count = users = benben = 0
        public_size = private_size = 0
    return {
        "public_notes": public_count,
        "private_notes": private_count,
        "notes_bytes": public_size + private_size,
        "users": users,
        "benben_posts": benben,
    }
