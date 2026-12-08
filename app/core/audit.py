"""审计日志：记录各用户的写操作（用户名 / IP 地址 / 操作内容 / 操作时间）。

数据落在统一存储层（键 ``audit_logs``；file/sqlite 后端即 ``audit_logs.json``），
管理后台「审计日志」页通过 ``GET /api/v1/admin/audit-logs`` 读取（见
``app/apps/api/admin.py``）。

采集方式
--------
1. **自动采集**：``middleware.register_request_hooks`` 的 ``after_request`` 钩子
   对已登录用户的写请求（POST/PUT/PATCH/DELETE 且响应 < 400）调用
   :func:`record_request`；操作内容由 :func:`describe` 按「方法 + 路径」映射成
   中文文案，未收录的路径回退为 ``METHOD /path``。
2. **显式记录**：登录 / 注册发生在会话建立之前、登出发生在会话销毁之后，钩子
   拿不到用户名，由认证视图直接调用 :func:`record`。

约定
----
- 只记录写操作：只读请求（浏览、列表、下载）不记，否则日志会被浏览行为淹没。
- 响应 >= 400 的请求不记：失败请求（含限流、CSRF 拒绝）不属于「已发生的操作」。
- 展示时按 ``audit.exclude_ips``（默认 ``127.0.0.1``）过滤：记录仍写入存储，
  只是不出现在后台列表里，避免管理员本机调试的记录刷屏。
- 存储异常只写日志、绝不抛给主流程：审计不能影响业务可用性。
- 超出 ``audit.max_entries``（默认 2000）丢弃最旧记录。
"""
from __future__ import annotations

import re
import secrets
import threading
import time

from app.core import config
from app.core.logger import create_logger
from app.core.storage import StorageError, storage

logger = create_logger("audit")

K_AUDIT_LOGS = "audit_logs"

# 写方法集合：只有这些方法会被自动采集
WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})

_lock = threading.Lock()

# ---------------------------------------------------------------------------
# 操作文案映射（方法 + 路径 → 中文描述）
# 顺序敏感：先命中先用，具体的规则必须排在宽泛规则之前。
# ---------------------------------------------------------------------------
_ANY = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_PUT_POST = frozenset({"POST", "PUT"})

_RULES: list[tuple[frozenset, re.Pattern, str]] = [
    # ---- JSON API（/api/v1，SPA 默认通道）----
    (frozenset({"POST"}), re.compile(r"^/api/v1/auth/login$"), "登录"),
    (frozenset({"POST"}), re.compile(r"^/api/v1/auth/register$"), "注册账号"),
    (frozenset({"POST"}), re.compile(r"^/api/v1/auth/logout$"), "退出登录"),
    (frozenset({"POST"}), re.compile(r"^/api/v1/auth/password$"), "修改密码"),
    (frozenset({"POST"}), re.compile(r"^/api/v1/notes$"), "新建笔记"),
    (_PUT_POST, re.compile(r"^/api/v1/notes/[^/]+$"), "保存笔记"),
    (frozenset({"DELETE"}), re.compile(r"^/api/v1/notes/[^/]+$"), "删除笔记"),
    (frozenset({"POST"}), re.compile(r"^/api/v1/notes/[^/]+/publish$"), "公开/取消公开笔记"),
    (frozenset({"POST"}), re.compile(r"^/api/v1/notes/[^/]+/pin$"), "置顶/取消置顶笔记"),
    (frozenset({"POST"}), re.compile(r"^/api/v1/shares$"), "创建分享链接"),
    (frozenset({"DELETE"}), re.compile(r"^/api/v1/shares/[^/]+$"), "删除分享链接"),
    (_PUT_POST, re.compile(r"^/api/v1/public/[^/]+$"), "通过分享链接保存笔记"),
    (frozenset({"POST"}), re.compile(r"^/api/v1/benben$"), "发布犇犇动态"),
    (frozenset({"POST"}), re.compile(r"^/api/v1/images$"), "上传图片"),
    (frozenset({"DELETE"}), re.compile(r"^/api/v1/images/[^/]+/[^/]+$"), "删除图片"),
    (frozenset({"POST"}), re.compile(r"^/api/v1/attachments$"), "上传附件"),
    (frozenset({"DELETE"}), re.compile(r"^/api/v1/attachments/[^/]+/[^/]+$"), "删除附件"),
    (_PUT_POST, re.compile(r"^/api/v1/settings$"), "修改个人设置"),
    (frozenset({"POST"}), re.compile(r"^/api/v1/notifications/read$"), "标记通知已读"),
    (_PUT_POST, re.compile(r"^/api/v1/admin/features$"), "保存功能开关"),
    (frozenset({"POST"}), re.compile(r"^/api/v1/admin/notices$"), "发布全站通知"),
    (frozenset({"POST"}), re.compile(r"^/api/v1/admin/notices/[^/]+/withdraw$"), "撤回全站通知"),
    # ---- 旧版 Jinja 路由（RUSIN_LEGACY_UI=1）----
    (frozenset({"POST"}), re.compile(r"^/login$"), "登录"),
    (frozenset({"POST"}), re.compile(r"^/register$"), "注册账号"),
    (frozenset({"POST"}), re.compile(r"^/logout$"), "退出登录"),
    (frozenset({"POST"}), re.compile(r"^/user/[^/]+/[^/]+/delete$"), "删除笔记"),
    (frozenset({"POST"}), re.compile(r"^/user/[^/]+/[^/]+/publish$"), "公开/取消公开笔记"),
    (frozenset({"POST"}), re.compile(r"^/user/[^/]+/[^/]+/pin$"), "置顶/取消置顶笔记"),
    (frozenset({"POST"}), re.compile(r"^/user/[^/]+/import$"), "导入笔记"),
    (frozenset({"POST"}), re.compile(r"^/user/[^/]+/shares/delete$"), "删除分享链接"),
    (frozenset({"POST"}), re.compile(r"^/user/[^/]+/shares/?$"), "创建分享链接"),
    (frozenset({"POST"}), re.compile(r"^/user/[^/]+/todos/add$"), "新增待办"),
    (frozenset({"POST"}), re.compile(r"^/user/[^/]+/todos/[^/]+/toggle$"), "切换待办状态"),
    (frozenset({"POST"}), re.compile(r"^/user/[^/]+/todos/[^/]+/delete$"), "删除待办"),
    (frozenset({"POST"}), re.compile(r"^/user/[^/]+/todos/clear-done$"), "清理已完成待办"),
    (frozenset({"POST"}), re.compile(r"^/user/[^/]+/images/delete$"), "删除图片"),
    (frozenset({"POST"}), re.compile(r"^/user/[^/]+/images$"), "上传图片"),
    (frozenset({"POST"}), re.compile(r"^/user/[^/]+/attachments/delete$"), "删除附件"),
    (frozenset({"POST"}), re.compile(r"^/user/[^/]+/attachments$"), "上传附件"),
    (frozenset({"POST"}), re.compile(r"^/user/[^/]+/settings$"), "修改个人设置"),
    (frozenset({"POST"}), re.compile(r"^/user/[^/]+/twofa$"), "修改双因素认证设置"),
    (frozenset({"POST"}), re.compile(r"^/user/[^/]+/email$"), "修改邮箱/手机号验证"),
    (frozenset({"POST"}), re.compile(r"^/user/[^/]+/oauth/[^/]+/unlink$"), "解绑第三方账号"),
    (frozenset({"POST"}), re.compile(r"^/user/[^/]+/[^/]+/?$"), "保存笔记"),
    (frozenset({"POST"}), re.compile(r"^/share/[^/]+/?$"), "通过分享链接保存笔记"),
    (frozenset({"POST"}), re.compile(r"^/benben$"), "发布犇犇动态"),
    (frozenset({"POST"}), re.compile(r"^/comments/.+$"), "发表评论"),
    (frozenset({"POST"}), re.compile(r"^/admin/features$"), "保存功能开关"),
    (frozenset({"POST"}), re.compile(r"^/admin/wiki/(edit|move|delete|rollback)(/.*)?$"), "管理 Wiki 页面"),
    (_ANY, re.compile(r"^/org/.+$"), "组织协作操作"),
]

# 高频且无审计价值的写请求：验证码校验、Markdown 预览渲染等
_SKIP_PATTERNS: tuple[re.Pattern, ...] = (
    re.compile(r"^/static/"),
    re.compile(r"^/api/v1/markdown/render$"),
    re.compile(r"^/api/v1/auth/captcha"),
    re.compile(r"^/login/captcha"),
)


def describe(method: str, path: str) -> str:
    """把「方法 + 路径」映射成可读的操作内容；未收录时回退为 ``METHOD /path``"""
    method = (method or "").upper()
    path = path or "/"
    for methods, pattern, label in _RULES:
        if method in methods and pattern.search(path):
            return label
    return f"{method} {path}"[:120]


def should_skip(path: str) -> bool:
    return any(p.search(path or "") for p in _SKIP_PATTERNS)


# ---------------------------------------------------------------------------
# 存储读写
# ---------------------------------------------------------------------------
def _read_all() -> list[dict]:
    try:
        data = storage.get(K_AUDIT_LOGS)
    except StorageError as e:
        logger.error(f"[错误] 读取审计日志失败: {e}")
        return []
    if isinstance(data, dict):  # 兼容误写入的字典形态
        data = data.get("items")
    if not isinstance(data, list):
        return []
    return [item for item in data if isinstance(item, dict)]


def record(username: str, action: str, ip: str = "", method: str = "",
           path: str = "") -> dict | None:
    """写入一条审计记录；失败只记日志并返回 None（不影响主流程）"""
    if not config.AUDIT_ENABLED:
        return None
    username = (username or "").strip()
    if not username:
        return None

    item = {
        "id": secrets.token_hex(8),
        "user": username[:64],
        "ip": (ip or "")[:64],
        "action": (action or "")[:120],
        "method": (method or "").upper()[:10],
        "path": (path or "")[:300],
        "created_at": time.time(),
    }
    try:
        with _lock:
            with storage.lock(K_AUDIT_LOGS):
                items = _read_all()
                items.insert(0, item)  # 最新在前
                max_entries = int(getattr(config, "AUDIT_MAX_ENTRIES", 2000) or 2000)
                if len(items) > max_entries:
                    items = items[:max_entries]
                if not storage.set(K_AUDIT_LOGS, items):
                    logger.error("[错误] 写入审计日志失败")
                    return None
    except Exception as e:  # 存储层异常/锁失败都不应影响业务请求
        logger.error(f"[错误] 写入审计日志异常: {e}")
        return None
    return dict(item)


def record_request(username: str | None, ip: str, method: str, path: str,
                   status: int) -> dict | None:
    """请求钩子入口：只记录已登录用户的成功写请求"""
    if not config.AUDIT_ENABLED or not username:
        return None
    method = (method or "").upper()
    if method not in WRITE_METHODS:
        return None
    if status >= 400:
        return None
    if should_skip(path):
        return None
    return record(username, describe(method, path), ip, method, path)


def list_logs(query: str = "", page: int = 1, per_page: int = 20,
              include_excluded: bool = False) -> dict:
    """分页读取审计日志（最新在前）。

    默认过滤 ``audit.exclude_ips``（127.0.0.1）；``query`` 同时匹配用户名、
    操作内容、IP 与路径，便于管理员按人/按动作检索。
    """
    items = _read_all()
    excluded = frozenset(getattr(config, "AUDIT_EXCLUDE_IPS", frozenset({"127.0.0.1"})))
    if not include_excluded:
        items = [i for i in items if str(i.get("ip") or "") not in excluded]

    needle = (query or "").strip().lower()
    if needle:
        items = [
            i for i in items
            if needle in str(i.get("user", "")).lower()
            or needle in str(i.get("action", "")).lower()
            or needle in str(i.get("ip", "")).lower()
            or needle in str(i.get("path", "")).lower()
        ]

    try:
        per_page = min(100, max(1, int(per_page)))
    except (TypeError, ValueError):
        per_page = 20
    try:
        page = max(1, int(page))
    except (TypeError, ValueError):
        page = 1

    total = len(items)
    pages = max(1, (total + per_page - 1) // per_page)
    page = min(page, pages)
    start = (page - 1) * per_page
    return {
        "items": items[start:start + per_page],
        "total": total,
        "page": page,
        "per_page": per_page,
        "pages": pages,
        "query": query or "",
        "excluded_ips": sorted(excluded),
    }
