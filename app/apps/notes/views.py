"""私有笔记 App：/user/<u>、/user/<u>/<id> 的查看、编辑、删除、置顶与 Markdown 预览。

笔记底层读写（存储无关）见 app.core.notes；标签 / 文件夹 / 置顶见
app.core.tags / folders / pins。
"""
from flask import (
    Blueprint, Response, abort, g, jsonify, redirect, render_template, request, url_for,
)

from app.core import config
from app.core.concurrency import write_guard
from app.core.extensions import cache, limiter
from app.core.feature_flags import feature_enabled, require_feature
from app.core.i18n import t
from app.apps.attachments.service import note_attachment_quota_ok
from app.core.notes import (
    generate_unique_note_id,
    get_note_mtime,
    list_user_notes,
    list_user_notes_detailed,
    note_exists,
    read_note,
    search_user_notes,
    validate_username_namespace,
    write_note,
)
from app.core.folders import (
    build_folder_tree,
    folder_in_subtree,
    get_note_folder,
    get_user_note_folders,
    parse_folder_input,
    set_note_folder,
)
from app.core.pins import get_user_pins, toggle_note_pin
from app.core.store import list_user_shares
from app.core.tags import (
    count_user_tags,
    get_note_tags,
    get_user_note_tags,
    parse_tag_input,
    set_note_tags,
)
from app.core.utils import format_note_time, format_size, render_latex_head, render_markdown_html
from app.core.visibility import get_user_public_notes, is_note_public, set_note_public
from app.apps.common.helpers import (
    build_note_context,
    check_note_id,
    page_cache_key,
    purge_page_cache,
    require_auth,
)
from app.apps.notes.service import (
    build_export_md, build_export_zip, import_notes,
)

bp = Blueprint("notes", __name__)


def _list_view_filtered() -> bool:
    """?tag= / ?folder= 筛选视图不缓存：置顶切换、标签/文件夹保存等写操作
    只清理未过滤的基础缓存键，筛选变体若参与缓存会向刚操作完的用户展示
    过期内容（写后立即可见优先于这部分缓存收益；未过滤列表仍正常缓存）。
    导入结果提示（?imported=/?import_err=）是一次性横幅，同样不得进缓存。"""
    return bool((request.args.get("tag") or "").strip()
                or (request.args.get("folder") or "").strip()
                or (request.args.get("imported") or "").strip()
                or (request.args.get("import_err") or "").strip())


@bp.route("/user/<username>", methods=["GET"])
@bp.route("/user/<username>/", methods=["GET"])
@limiter.limit(lambda: f"{config.GET_RATE_MAX} per {config.GET_RATE_WINDOW} second")
@cache.cached(timeout=config.CACHE_TIMEOUT_NOTES, make_cache_key=page_cache_key,
              unless=_list_view_filtered)
def user_root(username):
    if not validate_username_namespace(username):
        abort(400)
    require_auth(username)
    detailed = list_user_notes_detailed(username)
    note_ids = {row["id"] for row in detailed}
    # 标签 / 文件夹 / 置顶（仅私有笔记）：标签云 + ?tag=/?folder=（子树）筛选
    tags_enabled = feature_enabled("note_tags")
    folders_enabled = feature_enabled("note_folders")
    pins_enabled = feature_enabled("note_pins")
    user_tags = get_user_note_tags(username) if tags_enabled else {}
    user_folders = get_user_note_folders(username) if folders_enabled else {}
    user_pins = get_user_pins(username) if pins_enabled else {}
    public_enabled = feature_enabled("public_notes")
    user_public = get_user_public_notes(username) if public_enabled else {}
    tag_cloud = count_user_tags(username, note_ids=note_ids) if tags_enabled else []
    active_tag = (request.args.get("tag") or "").strip()[:config.MAX_TAG_LENGTH] if tags_enabled else ""
    active_folder = (request.args.get("folder") or "").strip()[:config.MAX_FOLDER_NAME_LENGTH] if folders_enabled else ""
    # 排序：置顶笔记在前（组内按置顶时间倒序），其余按修改时间倒序
    rows = []
    for row in detailed:
        nid = row["id"]
        if active_tag and active_tag not in user_tags.get(nid, []):
            continue
        if active_folder and not folder_in_subtree(user_folders.get(nid, ""), active_folder):
            continue
        rows.append((nid, row.get("mtime") or 0, row.get("size")))
    rows.sort(key=lambda r: (1, user_pins.get(r[0], 0)) if r[0] in user_pins else (0, r[1]),
              reverse=True)
    items = []
    for nid, mtime, size in rows:
        items.append({
            "id": nid,
            "mtime": format_note_time(mtime) if mtime else "",
            "size": format_size(size) if size is not None else "",
            "tags": user_tags.get(nid, []),
            "folder": user_folders.get(nid, "") if folders_enabled else "",
            "pinned": nid in user_pins,
            "public": nid in user_public,
        })
    folder_tree = build_folder_tree(items) if folders_enabled else None
    # 导入结果一次性提示（由 /import 重定向带回查询参数）
    lang = getattr(g, "lang", "zh")
    import_msg = ""
    err_key = (request.args.get("import_err") or "").strip()
    if err_key in ("no_file", "too_large", "not_a_zip", "too_many_notes", "unsupported_type"):
        import_msg = t(lang, f"import_err_{err_key}")
    else:
        imported = (request.args.get("imported") or "").strip()
        if imported.isdigit():
            skipped = (request.args.get("skipped") or "").strip()
            import_msg = t(lang, "import_result", imported=imported,
                           skipped=skipped if skipped.isdigit() else "0")
    return render_template(
        "notes/user_list.html",
        username=username,
        items=items,
        folder_tree=folder_tree,
        tags_enabled=tags_enabled,
        tag_cloud=tag_cloud,
        active_tag=active_tag,
        folders_enabled=folders_enabled,
        active_folder=active_folder,
        pins_enabled=pins_enabled,
        public_enabled=public_enabled,
        import_msg=import_msg,
        transfer_enabled=feature_enabled("notes_import_export"),
    )


@bp.route("/user/<username>/new", methods=["GET"])
@limiter.limit(lambda: f"{config.GET_RATE_MAX} per {config.GET_RATE_WINDOW} second")
def user_new(username):
    if not validate_username_namespace(username):
        abort(400)
    require_auth(username)
    new_id = generate_unique_note_id(username)
    return redirect(url_for("notes.user_note_get", username=username, note_id=new_id))


@bp.route("/user/<username>/export", methods=["GET"])
@require_feature("notes_import_export")
@limiter.limit(lambda: f"{config.GET_RATE_MAX} per {config.GET_RATE_WINDOW} second")
def user_export(username):
    """批量导出当前用户全部笔记：默认 ZIP（含 manifest，可还原归类），
    ?format=md 导出为单个 Markdown 文件。仅本人可导出。"""
    if not validate_username_namespace(username):
        abort(400)
    require_auth(username)
    fmt = (request.args.get("format") or "zip").lower()
    if fmt == "md":
        data, filename = build_export_md(username)
        mimetype = "text/markdown; charset=utf-8"
    else:
        data, filename = build_export_zip(username)
        mimetype = "application/zip"
    resp = Response(data, mimetype=mimetype)
    resp.headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    resp.headers["Cache-Control"] = "no-store"
    return resp


@bp.route("/user/<username>/import", methods=["POST"])
@require_feature("notes_import_export")
@limiter.limit(lambda: f"{config.RATE_MAX} per {config.RATE_WINDOW} second")
def user_import(username):
    """批量导入：接收 multipart 文件（.zip / .md / .txt），写入当前用户笔记。
    不覆盖既有笔记（ID 冲突自动改名），完成后带结果参数重定向回列表页。"""
    if not validate_username_namespace(username):
        abort(400)
    require_auth(username)
    slot = write_guard.try_acquire(username, config.MAX_CONCURRENT_WRITES)
    if slot is None:
        abort(429)
    try:
        upload = request.files.get("file")
        if not upload or not upload.filename:
            result = {"imported": [], "skipped": 0, "error": "no_file"}
        else:
            raw = upload.read(config.NOTE_TRANSFER_MAX_FILE_BYTES + 1)
            result = import_notes(username, upload.filename, raw)
        purge_page_cache([f"/user/{username}", f"/user/{username}/"], viewers=(username,))
        base = url_for("notes.user_root", username=username)
        if result.get("error"):
            return redirect(f"{base}?import_err={result['error']}")
        return redirect(f"{base}?imported={len(result['imported'])}&skipped={result['skipped']}")
    finally:
        slot.release()


@bp.route("/user/<username>/refs", methods=["GET"])
@limiter.limit(lambda: f"{config.GET_RATE_MAX} per {config.GET_RATE_WINDOW} second")
def user_refs_search(username):
    """快捷引用搜索 API（#87）：返回当前用户笔记中 ID / 首行标题匹配 q 的笔记。

    必须注册在 /user/<username>/<note_id> 之前，否则 refs 会被当作笔记 ID。
    结果含笔记标题，不缓存（按查询词与登录用户隔离）。
    """
    if not validate_username_namespace(username):
        abort(400)
    require_auth(username)
    if not feature_enabled("note_refs"):
        abort(404)
    q = (request.args.get("q") or "").strip()[:64]
    return jsonify({"items": search_user_notes(username, q)})


@bp.route("/user/<username>/<note_id>", methods=["GET"])
@bp.route("/user/<username>/<note_id>/", methods=["GET"])
@limiter.limit(lambda: f"{config.GET_RATE_MAX} per {config.GET_RATE_WINDOW} second")
def user_note_get(username, note_id):
    if not validate_username_namespace(username):
        abort(400)
    check_note_id(note_id)
    require_auth(username)
    content = read_note(username, note_id)
    ctx = build_note_context(note_id, username=username, mtime=get_note_mtime(username, note_id))
    # 快捷引用（#87）：仅在自己的笔记编辑页启用 # 自动补全与预览链接化
    note_refs = None
    if feature_enabled("note_refs"):
        note_refs = {
            "api": url_for("notes.user_refs_search", username=username),
            "ids": list_user_notes(username),
            "prefix": f"/user/{username}",
        }
    # 笔记标签 / 文件夹（仅私有笔记编辑页；world/share 复用本模板但不启用）
    note_tags_enabled = feature_enabled("note_tags")
    note_tags_value = ", ".join(get_note_tags(username, note_id)) if note_tags_enabled else ""
    note_folders_enabled = feature_enabled("note_folders")
    note_folder_value = get_note_folder(username, note_id) if note_folders_enabled else ""
    folder_options = sorted({f for f in get_user_note_folders(username).values() if f}) \
        if note_folders_enabled else []
    # 图床上传 API（编辑器粘贴/拖拽上传用；world/share 页不启用）
    note_images_api = url_for("images.images_upload", username=username) \
        if feature_enabled("note_images") else None
    # 附件上传 API（编辑器上传附件用；world/share 页不启用）
    note_attachments_api = url_for("attachments.attachments_upload", username=username) \
        if feature_enabled("note_attachments") else None
    return render_template(
        "notes/note_edit.html",
        note_id=note_id,
        username=username,
        content=content,
        is_world=False,
        action_url=url_for("notes.user_note_post", username=username, note_id=note_id),
        note_refs=note_refs,
        note_tags_enabled=note_tags_enabled,
        note_tags_value=note_tags_value,
        note_folders_enabled=note_folders_enabled,
        note_folder_value=note_folder_value,
        folder_options=folder_options,
        note_images_api=note_images_api,
        note_attachments_api=note_attachments_api,
        note_delete_url=url_for("notes.user_note_delete", username=username, note_id=note_id),
        note_publish_url=url_for("notes.user_note_publish", username=username, note_id=note_id)
        if feature_enabled("public_notes") else None,
        note_is_public=is_note_public(username, note_id),
        note_public_url=f"/p/{username}/{note_id}",
        **ctx,
    )


@bp.route("/user/<username>/<note_id>", methods=["POST"])
@bp.route("/user/<username>/<note_id>/", methods=["POST"])
@limiter.limit(lambda: f"{config.SAVE_RATE_MAX} per {config.SAVE_RATE_WINDOW} second")
def user_note_post(username, note_id):
    if not validate_username_namespace(username):
        abort(400)
    check_note_id(note_id)
    require_auth(username)
    # 慢速请求体读取前先占用单用户写槽位（IP 限流挡不住少量长连接）
    slot = write_guard.try_acquire(username, config.MAX_CONCURRENT_WRITES)
    if slot is None:
        abort(429)
    try:
        content = request.form.get("content", "")
        # 单笔记附件配额：内容引用的附件总量不得超过限制
        if content and feature_enabled("note_attachments") and not note_attachment_quota_ok(username, content):
            return jsonify({"error": t(getattr(g, "lang", "zh"), "err_attachment_note_quota",
                                       total=config.MAX_ATTACHMENT_PER_NOTE_KB)}), 400
        if not write_note(username, note_id, content):
            abort(500)
        # 标签/文件夹随内容保存；内容空即删笔记，钩子已清理，只更新仍存在笔记
        if content:
            if feature_enabled("note_tags"):
                set_note_tags(username, note_id, parse_tag_input(request.form.get("tags", "")))
            if feature_enabled("note_folders"):
                set_note_folder(username, note_id, parse_folder_input(request.form.get("folder", "")))
        # 清理所有者私有页、笔记列表页与首页缓存（列表/首页均依赖笔记内容）
        purge_page_cache(
            ["/", f"/user/{username}", f"/user/{username}/",
             f"/user/{username}/{note_id}", f"/user/{username}/{note_id}/",
             f"/user/{username}/{note_id}.md", f"/user/{username}/{note_id}/md"],
            viewers=(username,),
        )
        return redirect(url_for("notes.user_note_get", username=username, note_id=note_id))
    finally:
        slot.release()


@bp.route("/user/<username>/<note_id>/delete", methods=["POST"], strict_slashes=False)
@limiter.limit(lambda: f"{config.RATE_MAX} per {config.RATE_WINDOW} second")
def user_note_delete(username, note_id):
    """删除笔记：编辑页与列表页的删除按钮共用。空内容即删除，
    write_note 的删除钩子会同步清理标签/文件夹/置顶。"""
    if not validate_username_namespace(username):
        abort(400)
    check_note_id(note_id)
    require_auth(username)
    if not note_exists(username, note_id):
        abort(404)
    # 删除会级联清掉指向该笔记的分享（notes.write_note 内），先取回 token 才能清分享页缓存
    tokens = [tok for tok, s in list_user_shares(username) if s.get("note_id") == note_id]
    if not write_note(username, note_id, ""):
        abort(500)
    purge_page_cache(
        ["/", f"/user/{username}", f"/user/{username}/",
         f"/user/{username}/{note_id}", f"/user/{username}/{note_id}/",
         f"/user/{username}/{note_id}.md", f"/user/{username}/{note_id}/md",
         f"/user/{username}/shares", f"/user/{username}/shares/"]
        + [f"/share/{tok}" for tok in tokens]
        + [f"/share/{tok}/md" for tok in tokens]
        + [f"/share/{tok}.md" for tok in tokens],
        viewers=(None, username),
    )
    return redirect(url_for("notes.user_root", username=username))


@bp.route("/user/<username>/<note_id>/publish", methods=["POST"], strict_slashes=False)
@require_feature("public_notes")
@limiter.limit(lambda: f"{config.RATE_MAX} per {config.RATE_WINDOW} second")
def user_note_publish(username, note_id):
    """公开 / 取消公开：公开后 /p/<user>/<id> 对未登录访客开放（旧版 UI 入口）。"""
    if not validate_username_namespace(username):
        abort(400)
    check_note_id(note_id)
    require_auth(username)
    if not note_exists(username, note_id):
        abort(404)
    want = (request.form.get("public") or "1").strip().lower() in ("1", "on", "true", "yes")
    # 空笔记不可公开：公开页必须有内容（空内容在 write_note 语义里等价于已删除）
    if want and not read_note(username, note_id):
        abort(400)
    if not set_note_public(username, note_id, want):
        abort(500)
    # 公开页不缓存；公开列表/首页可能展示这些笔记，清一次即可
    purge_page_cache(
        ["/", f"/user/{username}", f"/user/{username}/", f"/p/{username}/{note_id}"],
        viewers=(None, username),
    )
    return redirect(url_for("notes.user_note_get", username=username, note_id=note_id))


@bp.route("/user/<username>/<note_id>/pin", methods=["POST"])
@require_feature("note_pins")
@limiter.limit(lambda: f"{config.RATE_MAX} per {config.RATE_WINDOW} second")
def user_note_pin(username, note_id):
    """列表页图钉开关：切换置顶状态后回到列表页（保留 tag/folder 筛选）。"""
    if not validate_username_namespace(username):
        abort(400)
    check_note_id(note_id)
    require_auth(username)
    if not note_exists(username, note_id):
        abort(404)
    toggle_note_pin(username, note_id)
    purge_page_cache([f"/user/{username}", f"/user/{username}/"], viewers=(username,))
    args = {}
    for param in ("tag", "folder"):
        value = (request.form.get(param) or "").strip()
        if value:
            args[param] = value
    return redirect(url_for("notes.user_root", username=username, **args))


@bp.route("/user/<username>/<note_id>/md", methods=["GET"])
@bp.route("/user/<username>/<note_id>.md", methods=["GET"])
@limiter.limit(lambda: f"{config.GET_RATE_MAX} per {config.GET_RATE_WINDOW} second")
@cache.cached(timeout=config.CACHE_TIMEOUT_NOTES, make_cache_key=page_cache_key)
def user_md(username, note_id):
    if not validate_username_namespace(username):
        abort(400)
    check_note_id(note_id)
    require_auth(username)
    content = read_note(username, note_id)
    lang = getattr(g, "lang", "zh")
    return render_template(
        "notes/note_md.html",
        note_id=note_id,
        html_content=render_markdown_html(
            content, ref_namespace=username, ref_url_prefix=f"/user/{username}"),
        title_label=t(lang, "note_private_prefix"),
        back_url=url_for("notes.user_note_get", username=username, note_id=note_id),
        back_label=t(lang, "md_back_edit"),
        latex_head=render_latex_head(),
        username=username,
    )
