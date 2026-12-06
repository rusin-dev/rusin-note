"""媒体接口：图床与附件的上传、列表、下载。

上传校验链与旧版完全一致（图床：魔数 → 单图大小 → 用户配额；附件：类型黑名单
→ 单文件大小 → 单笔记配额 → 用户配额），并复用进程内并发闸门
（``concurrency``）：慢速上传/下载会长期占用 worker，仅靠 IP 限流拦不住。
"""
from __future__ import annotations

from flask import Response, g, request
from werkzeug.utils import secure_filename

from app.core import config
from app.core.extensions import limiter
from app.core.feature_flags import feature_enabled
from app.core.utils import format_size
from app.apps.api import bp, fail, login_required, msg, ok
from app.apps.attachments import service as att
from app.apps.images import service as img


def _limit_write():
    return f"{config.RATE_MAX} per {config.RATE_WINDOW} second"


def _limit_get():
    return f"{config.GET_RATE_MAX} per {config.GET_RATE_WINDOW} second"


# ---------------- 图床 ----------------


@bp.route("/images")
@login_required
@limiter.limit(_limit_get)
def images_list():
    if not feature_enabled("note_images"):
        return fail(msg("err_feature_disabled"), 403, "feature_disabled")
    username = g.current_user
    rows = []
    for image_id in img.list_user_images(username):
        rows.append({
            "id": image_id,
            "url": f"/api/v1/images/{username}/{image_id}",
            "size": img.get_image_size(username, image_id) or 0,
            "mtime": img.get_image_mtime(username, image_id) or 0,
        })
    rows.sort(key=lambda r: r["mtime"], reverse=True)
    return ok({
        "items": rows,
        "usage": {
            "used": img.user_image_usage(username),
            "total": config.MAX_IMAGE_TOTAL_BYTES,
            "used_text": format_size(img.user_image_usage(username)),
            "total_text": format_size(config.MAX_IMAGE_TOTAL_BYTES),
        },
    })


@bp.route("/images", methods=["POST"])
@login_required
@limiter.limit(_limit_write)
def images_upload():
    if not feature_enabled("note_images"):
        return fail(msg("err_feature_disabled"), 403, "feature_disabled")
    username = g.current_user

    file = request.files.get("file")
    data = file.read() if file is not None else b""
    ext = img.sniff_image_format(data)
    if ext is None:
        return fail(msg("err_image_format"), 400, "image_format")
    if len(data) > config.MAX_IMAGE_SIZE_BYTES:
        return fail(msg("err_image_too_large", max=config.MAX_IMAGE_SIZE_KB),
                    400, "image_too_large")
    if img.user_image_usage(username) + len(data) > config.MAX_IMAGE_TOTAL_BYTES:
        return fail(msg("err_image_quota", total=f"{config.MAX_IMAGE_TOTAL_KB} KB"),
                    400, "image_quota")

    image_id = img.generate_image_id(ext)
    if not img.write_image(username, image_id, data):
        return fail(msg("err_image_upload"), 500, "image_upload")

    url = f"/api/v1/images/{username}/{image_id}"
    return ok({"url": url, "id": image_id, "name": image_id,
               "markdown": f"![{image_id}]({url})"}, 201)


@bp.route("/images/<username>/<image_id>")
def images_read(username: str, image_id: str):
    """图床读取对匿名开放（公开笔记/分享页里的图片必须能直接加载）。"""
    if not img.validate_image_id(image_id):
        return fail("Not Found", 404, "not_found")
    data = img.read_image(username, image_id)
    if data is None:
        return fail("Not Found", 404, "not_found")
    resp = Response(data, mimetype=img.image_mimetype(image_id))
    resp.headers["Cache-Control"] = "private, max-age=31536000, immutable"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp


@bp.route("/images/<username>/<image_id>", methods=["DELETE"])
@login_required
@limiter.limit(_limit_write)
def images_delete(username: str, image_id: str):
    if username != g.current_user:
        return fail("无权操作该图片", 403, "forbidden")
    if not img.validate_image_id(image_id):
        return fail("Not Found", 404, "not_found")
    if not img.delete_image(username, image_id):
        return fail("删除失败", 500, "delete_failed")
    return ok({"deleted": True, "id": image_id})


# ---------------- 附件 ----------------


@bp.route("/attachments")
@login_required
@limiter.limit(_limit_get)
def attachments_list():
    if not feature_enabled("note_attachments"):
        return fail(msg("err_feature_disabled"), 403, "feature_disabled")
    username = g.current_user
    rows = []
    for attachment_id in att.list_user_attachments(username):
        meta = att.read_attachment_meta(username, attachment_id) or {}
        rows.append({
            "id": attachment_id,
            "name": meta.get("filename") or attachment_id,
            "url": f"/api/v1/attachments/{username}/{attachment_id}",
            "size": att.get_attachment_size(username, attachment_id) or 0,
            "mtime": att.get_attachment_mtime(username, attachment_id) or 0,
        })
    rows.sort(key=lambda r: r["mtime"], reverse=True)
    return ok({
        "items": rows,
        "usage": {
            "used": att.user_attachment_usage(username),
            "total": config.MAX_ATTACHMENT_TOTAL_BYTES,
            "used_text": format_size(att.user_attachment_usage(username)),
            "total_text": format_size(config.MAX_ATTACHMENT_TOTAL_BYTES),
        },
    })


@bp.route("/attachments", methods=["POST"])
@login_required
@limiter.limit(_limit_write)
def attachments_upload():
    if not feature_enabled("note_attachments"):
        return fail(msg("err_feature_disabled"), 403, "feature_disabled")
    username = g.current_user

    slot = att.try_acquire_upload(username)
    if slot is None:
        resp, status = fail(msg("err_attachment_upload_busy",
                                max=config.MAX_CONCURRENT_ATTACHMENT_UPLOADS), 429,
                            "upload_busy")
        resp.headers["Retry-After"] = "1"
        return resp, status
    try:
        file = request.files.get("file")
        if not file or not file.filename:
            return fail(msg("err_attachment_no_file"), 400, "no_file")
        filename = secure_filename(file.filename) or "unnamed"

        is_valid, error_key = att.validate_attachment_type(filename)
        if not is_valid:
            return fail(msg(error_key), 400, "attachment_type")

        data = file.read()
        if not data:
            return fail(msg("err_attachment_empty"), 400, "attachment_empty")
        if len(data) > config.MAX_ATTACHMENT_SIZE_BYTES:
            return fail(msg("err_attachment_too_large",
                            max=config.MAX_ATTACHMENT_SIZE_KB), 400, "attachment_too_large")

        editor_content = request.form.get("content", "")
        if editor_content and not att.note_attachment_quota_ok(username, editor_content, len(data)):
            return fail(msg("err_attachment_note_quota",
                            total=config.MAX_ATTACHMENT_PER_NOTE_KB), 400,
                        "note_attachment_quota")
        if att.user_attachment_usage(username) + len(data) > config.MAX_ATTACHMENT_TOTAL_BYTES:
            return fail(msg("err_attachment_quota",
                            total=f"{config.MAX_ATTACHMENT_TOTAL_KB} KB"), 400,
                        "attachment_quota")

        attachment_id = att.generate_attachment_id(filename)
        content_type = att.attachment_content_type(filename)
        if not att.write_attachment(username, attachment_id, data, filename, content_type):
            return fail(msg("err_attachment_upload"), 500, "attachment_upload")

        url = f"/api/v1/attachments/{username}/{attachment_id}"
        return ok({"id": attachment_id, "name": filename, "url": url,
                   "size": len(data), "markdown": f"[{filename}]({url})"}, 201)
    finally:
        slot.release()


@bp.route("/attachments/<username>/<attachment_id>")
@login_required
@limiter.limit(_limit_get)
def attachments_download(username: str, attachment_id: str):
    """附件下载默认禁止匿名（与旧版 ``attachments.allow_anonymous_download=false`` 一致）。"""
    if not att.validate_attachment_id(attachment_id):
        return fail("Not Found", 404, "not_found")

    slot = att.try_acquire_download(g.current_user, getattr(g, "client_ip", ""))
    if slot is None:
        resp, status = fail(msg("err_attachment_download_busy"), 429, "download_busy")
        resp.headers["Retry-After"] = "1"
        return resp, status

    data = att.read_attachment(username, attachment_id)
    if data is None:
        slot.release()
        return fail("Not Found", 404, "not_found")

    meta = att.read_attachment_meta(username, attachment_id) or {}
    filename = meta.get("filename") or attachment_id

    resp = Response(att.stream_attachment(data, slot),
                    mimetype=meta.get("content_type") or "application/octet-stream")
    resp.headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    resp.headers["Cache-Control"] = "private, no-store"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    # 生成器正常结束/客户端断开/异常三条路径都要归还名额
    resp.call_on_close(slot.release)
    return resp


@bp.route("/attachments/<username>/<attachment_id>", methods=["DELETE"])
@login_required
@limiter.limit(_limit_write)
def attachments_delete(username: str, attachment_id: str):
    if username != g.current_user:
        return fail("无权操作该附件", 403, "forbidden")
    if not att.validate_attachment_id(attachment_id):
        return fail("Not Found", 404, "not_found")
    if not att.delete_attachment(username, attachment_id):
        return fail("删除失败", 500, "delete_failed")
    return ok({"deleted": True, "id": attachment_id})
