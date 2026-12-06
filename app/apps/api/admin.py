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
from app.core.utils import format_size
from app.apps.api import bp, body, fail, lang, msg, ok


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
    "oauth_github",
    "oauth_google",
    "oauth_microsoft",
    "oauth_wechat",
    "oauth_qq",
    "oauth_server",         # OIDC Provider
    "login_captcha",        # 后端有验证码接口，前端登录页暂未交互
    "two_factor_auth",
    "email_verify",
    "phone_verify",
})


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
