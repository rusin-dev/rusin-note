"""旧版媒体 URL 兼容层：``/image/<user>/<id>`` 与 ``/attachment/<user>/<id>``。

为什么需要
----------
历史笔记正文里写死的是旧版地址（``/image/alice/abc.png``、``/attachment/alice/x.zip``），
这些地址由旧版 images / attachments 蓝图提供，v2.0 不注册旧 HTML 蓝图，若不补这两个
路由，所有历史笔记会裂图 / 附件 404。

策略
----
- 只补「读」：上传走 ``/api/v1``，旧上传入口（HTML 表单页）不再提供。
- 权限与旧版逐条对齐：图床公开（缓存 public 1 天，故关闭开关后历史图仍可看）；
  附件默认禁止匿名下载（401），登录后受单用户在途下载闸门约束（429 + Retry-After），
  响应缓存 private。名额在生成器 finally 与 ``call_on_close`` 两条路径归还。
"""
from __future__ import annotations

import re

from flask import Blueprint, Response, abort, g, request

from app.core import config
from app.core.extensions import limiter
from app.core.i18n import t
from app.core.logger import create_logger
from app.apps.attachments.service import (
    attachment_content_type,
    read_attachment,
    read_attachment_meta,
    stream_attachment,
    try_acquire_download,
    validate_attachment_id,
)
from app.apps.images.service import (
    image_mimetype,
    read_image,
    validate_image_id,
)

bp = Blueprint("legacy_media", __name__)
logger = create_logger("legacy_media")

_USERNAME_RE = re.compile(r"^[a-zA-Z0-9_\-]+$")


def _content_disposition(filename: str, content_type: str) -> str:
    """与旧版一致：可内联预览的类型走 inline，其余走附件下载。"""
    safe = re.sub(r'[\x00-\x1f\x7f"\\]', "_", str(filename or "")) or "attachment"
    inline = (content_type == "application/pdf"
              or content_type.startswith(("image/", "audio/", "video/")))
    return f'{"inline" if inline else "attachment"}; filename="{safe}"'


@bp.route("/image/<username>/<image_id>")
def image_user(username: str, image_id: str):
    """用户图床图片。刻意不校验功能开关：关闭上传后历史图片仍须可访问。"""
    if not _USERNAME_RE.match(username) or not validate_image_id(image_id):
        abort(404)
    data = read_image(username, image_id)
    if data is None:
        abort(404)
    resp = Response(data, mimetype=image_mimetype(image_id))
    resp.headers["Cache-Control"] = "public, max-age=86400"
    return resp


@bp.route("/attachment/<username>/<attachment_id>")
@limiter.limit(lambda: f"{config.ATTACHMENT_DOWNLOAD_RATE_MAX} per "
                       f"{config.ATTACHMENT_DOWNLOAD_RATE_WINDOW} second")
def attachment_user(username: str, attachment_id: str):
    """用户附件下载：默认必须登录，且受单用户在途下载上限约束。"""
    lang = getattr(g, "lang", "zh")
    if not _USERNAME_RE.match(username) or not validate_attachment_id(attachment_id):
        abort(404)

    viewer = getattr(g, "current_user", None)
    if not viewer and not config.ATTACHMENTS_ALLOW_ANONYMOUS_DOWNLOAD:
        logger.warning("匿名下载附件被拒绝：ip=%s path=/attachment/%s/%s",
                       getattr(g, "client_ip", "?"), username, attachment_id)
        abort(401, description=t(lang, "err_attachment_download_login_required"))

    slot = try_acquire_download(viewer, getattr(g, "client_ip", None))
    if slot is None:
        abort(429, description=t(lang, "err_attachment_download_busy",
                                 max=config.MAX_CONCURRENT_ATTACHMENT_DOWNLOADS))

    try:
        data = read_attachment(username, attachment_id)
        if data is None:
            abort(404)
        meta = read_attachment_meta(username, attachment_id) or {}
        content_type = meta.get("content_type") or attachment_content_type(attachment_id)
        filename = meta.get("filename") or attachment_id
        resp = Response(stream_attachment(data, slot), mimetype=content_type)
        resp.headers["Content-Disposition"] = _content_disposition(filename, content_type)
        resp.headers["Content-Length"] = str(len(data))
        # 附件需登录：只能私有缓存，public 会被共享缓存回放给未登录访客
        resp.headers["Cache-Control"] = "private, max-age=86400"
        # 兜底释放：正常传完由生成器 finally 释放，这里覆盖「响应被提前关闭」的路径
        resp.call_on_close(slot.release)
        return resp
    except Exception:
        # 出错/404/任何异常都必须归还名额，否则该用户永久占用一个槽位
        slot.release()
        raise
