"""公开笔记页面（旧版 Jinja UI）：/p/<username>/<note_id>。

已登录用户的私有笔记被设为「公开」后，任一未登录访客都能通过该地址读到
渲染结果；取消公开或删除笔记立即 404。SPA 模式下同一地址由前端路由接管
（数据来自 ``/api/v1/public/notes/<u>/<id>``），本模块只在
``RUSIN_LEGACY_UI=1`` 时注册。
"""
from flask import Blueprint, abort, g, render_template

from app.core import config
from app.core.extensions import limiter
from app.core.feature_flags import require_feature
from app.core.i18n import t
from app.core.notes import read_note, validate_note_id, validate_username_namespace
from app.core.utils import render_latex_head, render_markdown_html
from app.core.visibility import is_note_public
from app.apps.common.helpers import check_note_id

bp = Blueprint("public_notes", __name__)


@bp.route("/p/<username>/<note_id>", methods=["GET"], strict_slashes=False)
@require_feature("public_notes")
@limiter.limit(lambda: f"{config.GET_RATE_MAX} per {config.GET_RATE_WINDOW} second")
def public_note_get(username, note_id):
    # 未公开 / 已删除 / 命名空间非法统一 404，不泄漏笔记是否存在
    if not validate_username_namespace(username):
        abort(404)
    check_note_id(note_id)
    if not validate_note_id(note_id) or not is_note_public(username, note_id):
        abort(404)
    content = read_note(username, note_id)
    if not content:
        abort(404)
    lang = getattr(g, "lang", "zh")
    # 快捷引用不解析：公开页里的 #id 只能链到别的公开页，而对方随时可能取消
    # 公开，逐条判断反而让页面出现不可预期的断链。
    return render_template(
        "notes/note_md.html",
        note_id=note_id,
        html_content=render_markdown_html(content),
        title_label=t(lang, "note_public_prefix"),
        # 公开页没有「上一级」页面（作者视角的编辑页对访客不可用），只留首页入口
        back_url="",
        back_label="",
        latex_head=render_latex_head(),
    )
