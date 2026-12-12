"""管理后台接口（``/api/v1/admin/*``）：功能开关、站点概览、用户目录。

与旧版 ``/admin/features`` 的语义严格对齐（见 ``app/apps/admin/views.py``）：

- **非管理员一律 404**，不返回 403 —— 不泄漏管理页是否存在。接口侧返回
  JSON ``not_found``，前端据此走 404 页。
- **保存后立即生效**：``set_flags`` 写入存储并强制刷新进程内缓存，随后
  ``cache.clear()`` 清空页面缓存（旧版同理，缓存页含旧功能入口）。
- **只接受注册表内的键**（``FEATURE_KEYS``）：注册表外的键忽略，避免脏数据
  被写进 ``feature_flags``。
- 写操作是「局部覆盖」：只改请求里出现的键，其余保持当前值（旧版表单一次
  提交全部键，结果等价，但局部覆盖对并发修改更友好）。

``_PENDING_FEATURES`` 只是**展示信息**：v2.0 尚未迁移的旧功能（wiki、组织、
OAuth、2FA 等）其开关仍可切换、后端 core 仍生效，但本版本没有对应页面入口。
标注出来是为了避免管理员以为「打开就有入口」。每迁移一个功能，就从这里删掉。
"""
from __future__ import annotations

from functools import wraps

from flask import g, request

from app.core import config, store
from app.core.extensions import cache, limiter
from app.core.feature_flags import (
    FEATURE_KEYS,
    get_all_features,
    get_grouped_features,
    is_admin,
    set_flags,
)
from app.core.notes import get_stats, list_user_notes_detailed
from app.core.storage import storage
from app.core.utils import format_note_time, format_size
from app.apps.api import bp, body, fail, lang, msg, ok
from app.apps.notifications import service as notices_service


def _txt(zh: str, en: str) -> str:
    """双语文案：i18n 字典里没有对应键时使用（核心字典不轻易扩键）。"""
    return en if lang() == "en" else zh

# v2.0 未接入前端入口的功能（开关可切换，但本版本没有页面/接口消费它）
_PENDING_FEATURES = frozenset({
    "world_notes",          # 公开笔记广场（v2.0 只有分享链接，无 /world 列表）
    "notes_import_export",  # 笔记批量导入导出
    "downloads",            # 桌面客户端下载页
    "comments",             # 笔记评论
    "wiki",                 # 内置文档站
    "avatar",               # 头像（session 已带 URL，前端尚未展示）
    "orgs",                 # 组织/团队协作
    "gitee_sync",           # Gitee 仓库同步
    "oauth_server",         # OIDC Provider（客户端审核页仍只在旧版 UI）
    "two_factor_auth",
    "email_verify",
    "phone_verify",
})


# 少数开关单看名称容易误判，补一句说明（前端在开关行内以浅色小字展示）
_FEATURE_HINTS = {
    "register_password": (
        "关闭后密码注册入口停用，仅第三方登录（CP OAuth）可创建账号；"
        "「开放注册」是总闸，关掉后第三方注册也会一并停止",
        "When off, password sign-up is disabled and only third-party login (CP OAuth) "
        "can create accounts. Open Registration is the master switch and also stops "
        "third-party sign-up.",
    ),
    "open_register": (
        "总闸：关闭后任何人都无法新建账号（含第三方登录）",
        "Master switch: when off, nobody can create accounts, third-party login included.",
    ),
}


def _hint_of(key: str) -> str:
    zh_en = _FEATURE_HINTS.get(key)
    if not zh_en:
        return ""
    return zh_en[1] if lang() == "en" else zh_en[0]


def _limit_get() -> str:
    return f"{config.GET_RATE_MAX} per {config.GET_RATE_WINDOW} second"


def _limit_write() -> str:
    return f"{config.RATE_MAX} per {config.RATE_WINDOW} second"


def admin_required(fn):
    """管理员闸门：非管理员得到与「路由不存在」相同的 404。"""

    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not is_admin(getattr(g, "current_user", None)):
            return fail("Not Found", 404, "not_found")
        return fn(*args, **kwargs)

    return wrapper


def _features_payload() -> dict:
    """功能开关的完整快照（分组 + 逐项状态 + 计数）。"""
    groups = []
    enabled_total = 0
    for group in get_grouped_features():
        items = []
        for item in group["features"]:
            key = item["key"]
            enabled = bool(item["enabled"])
            items.append({
                "key": key,
                "label": msg("feature_" + key),
                "icon": item["icon"],
                "enabled": enabled,
                "implemented": key not in _PENDING_FEATURES,
                "hint": _hint_of(key),
            })
            if enabled:
                enabled_total += 1
        groups.append({
            "id": group["id"],
            "label": msg("feature_group_" + group["id"]),
            "features": items,
            "enabled_count": sum(1 for i in items if i["enabled"]),
        })
    return {
        "groups": groups,
        "total": len(FEATURE_KEYS),
        "enabled": enabled_total,
        "admin_users": sorted(config.ADMIN_USERS),
        "current": getattr(g, "current_user", None),
    }


@bp.route("/admin/features")
@admin_required
@limiter.limit(_limit_get)
def admin_features_get():
    """当前功能开关状态。"""
    return ok(_features_payload())


@bp.route("/admin/features", methods=["PUT", "POST"])
@admin_required
@limiter.limit(_limit_write)
def admin_features_save():
    """局部更新功能开关，保存后立即生效。"""
    payload = body()
    flags = payload.get("flags")
    if not isinstance(flags, dict) or not flags:
        return fail(_txt("请提供要切换的功能开关", "No feature flags supplied"),
                    400, "bad_request")

    unknown = [k for k in flags if k not in FEATURE_KEYS]
    # 以当前状态为基线，只覆盖请求里出现的合法键
    stat = {item["key"]: bool(item["enabled"]) for item in get_all_features()}
    for key, value in flags.items():
        if key in FEATURE_KEYS:
            stat[key] = bool(value)

    if not set_flags(stat):
        return fail(_txt("保存失败，请稍后重试", "Failed to save, please retry"),
                    500, "save_failed")
    # 页面缓存里含旧的功能入口/统计卡片，必须整体失效
    cache.clear()

    data = _features_payload()
    data["saved"] = True
    data["changed"] = [k for k in flags if k in FEATURE_KEYS]
    if unknown:
        data["ignored"] = unknown
    return ok(data)


@bp.route("/admin/overview")
@admin_required
@limiter.limit(_limit_get)
def admin_overview():
    """站点级汇总：与旧版 ``/count`` 同一数据源（``get_stats`` 带 30s 缓存）。"""
    pub_cnt, pub_size, priv_cnt, priv_size, user_cnt, benben_cnt = get_stats()
    features = get_all_features()
    return ok({
        "site": {
            "name": config.SITE_NAME or "",
            "storage": type(storage).__name__,
            "data_dir": str(getattr(config, "DATA_DIR", "")),
        },
        "stats": {
            "public_notes": pub_cnt,
            "public_size": pub_size,
            "public_size_text": format_size(pub_size),
            "private_notes": priv_cnt,
            "private_size": priv_size,
            "private_size_text": format_size(priv_size),
            "notes_total": pub_cnt + priv_cnt,
            "users": user_cnt,
            "benben_posts": benben_cnt,
        },
        "features": {
            "total": len(features),
            "enabled": sum(1 for f in features if f["enabled"]),
            "pending": len(_PENDING_FEATURES & set(FEATURE_KEYS)),
        },
    })


@bp.route("/admin/audit-logs")
@admin_required
@limiter.limit(_limit_get)
def admin_audit_logs():
    """审计日志（只读）：各用户的写操作记录，按时间倒序分页。

    每条记录含用户名、IP 地址、操作内容与操作时间；``audit.exclude_ips``
    （默认 127.0.0.1）的记录不出现在列表里。``q`` 同时匹配用户名、操作内容、
    IP 与请求路径。
    """
    query = (request.args.get("q") or "").strip()
    try:
        page = max(1, int(request.args.get("page", 1)))
        per_page = min(100, max(1, int(request.args.get("per_page", 20))))
    except (TypeError, ValueError):
        page, per_page = 1, 20

    from app.core import audit

    result = audit.list_logs(query=query, page=page, per_page=per_page)
    items = []
    for item in result["items"]:
        created_at = item.get("created_at") or 0
        items.append({
            "id": item.get("id") or "",
            "user": item.get("user") or "",
            "ip": item.get("ip") or "",
            "action": item.get("action") or "",
            "method": item.get("method") or "",
            "path": item.get("path") or "",
            "time": created_at,
            "time_text": format_note_time(created_at),
        })

    return ok({
        "items": items,
        "total": result["total"],
        "page": result["page"],
        "per_page": result["per_page"],
        "pages": result["pages"],
        "query": result["query"],
        "excluded_ips": result["excluded_ips"],
    })


@bp.route("/admin/notices")
@admin_required
@limiter.limit(_limit_get)
def admin_notices_list():
    """全站公告列表（含已撤回）：发布人/发布时间/状态，按时间倒序。"""
    return ok({
        "items": notices_service.list_site_notices(include_withdrawn=True),
        "total": len(notices_service.list_site_notices(include_withdrawn=True)),
    })


@bp.route("/admin/notices", methods=["POST"])
@admin_required
@limiter.limit(_limit_write)
def admin_notices_publish():
    """超级管理员发布全站通知：追加新记录，历史通知不会被覆盖。"""
    payload = body()
    title = str(payload.get("title", "")).strip()
    if not title:
        return fail(_txt("请填写通知标题", "Title is required"), 400, "missing_title")
    if len(title) > 200:
        return fail(_txt("通知标题不能超过 200 字", "Title is too long"), 400, "title_too_long")
    item = notices_service.publish_notice(
        getattr(g, "current_user", ""),
        title,
        str(payload.get("body", "")),
        str(payload.get("url", "")),
    )
    if not item:
        return fail(_txt("发布失败，请稍后重试", "Failed to publish, please retry"),
                    500, "publish_failed")
    return ok({"notice": notices_service.notice_payload(item)}, 201)


@bp.route("/admin/notices/<notice_id>/withdraw", methods=["POST"])
@admin_required
@limiter.limit(_limit_write)
def admin_notices_withdraw(notice_id: str):
    """撤回公告：撤回后对所有用户不可见，未读数同步减少。"""
    if not notices_service.withdraw_notice(notice_id):
        return fail(_txt("通知不存在或已撤回", "Notice not found or already withdrawn"),
                    404, "not_found")
    return ok({"id": notice_id, "withdrawn": True})


@bp.route("/admin/users")
@admin_required
@limiter.limit(_limit_get)
def admin_users():
    """用户目录（只读）：搜索 + 分页，笔记数按当前页逐用户取索引。"""
    query = (request.args.get("q") or "").strip()
    try:
        page = max(1, int(request.args.get("page", 1)))
        per_page = min(100, max(1, int(request.args.get("per_page", 20))))
    except (TypeError, ValueError):
        page, per_page = 1, 20

    # 多实例部署下用户表可能滞后，这里强制同步一次
    try:
        store.reload_users()
    except Exception:
        pass

    with store.users_lock:
        # 改名前占位记录（reserved_by）不是真实用户，过滤掉
        names = sorted(n for n, rec in store.users.items()
                       if not (isinstance(rec, dict) and rec.get("reserved_by")))
    if query:
        needle = query.lower()
        names = [n for n in names if needle in n.lower()]

    total = len(names)
    pages = max(1, (total + per_page - 1) // per_page)
    page = min(page, pages)
    start = (page - 1) * per_page
    window = names[start:start + per_page]

    items = []
    for name in window:
        record = store.users.get(name) or {}
        try:
            note_count = len(list_user_notes_detailed(name))
        except Exception:
            note_count = 0
        items.append({
            "name": name,
            "is_admin": is_admin(name),
            "has_password": bool(record.get("hash")),
            "note_count": note_count,
        })

    return ok({
        "items": items,
        "total": total,
        "page": page,
        "per_page": per_page,
        "pages": pages,
        "query": query,
    })
