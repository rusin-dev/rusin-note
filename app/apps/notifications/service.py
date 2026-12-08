"""站内通知：个人通知 + 全站公告的持久化、已读状态、未读数与撤回。

存储布局
--------
- ``notifications``（个人通知，见 ``add``）：按用户名存列表，保留原有去重与
  100 条上限语义（Gitee 同步失败等系统提醒仍走这里）。
- ``site_notices``（全站公告）：只存**一份**公告本体，含发布人、发布时间与
  撤回标记；每次发布追加新记录，历史永不覆盖、不截断。
- ``notice_reads``（每人对全站公告的已读 ID 集合）：撤回公告时无需逐用户删
  数据，列表/未读数天然不再包含它。

用户看到的通知 = 个人通知 + 未撤回的全站公告，统一按发布时间倒序。
时间一律按 UTC+8 格式化（``utils.format_utc8_time``），不依赖服务器时区。
"""
from __future__ import annotations

import secrets
import threading
import time

from app.core.logger import create_logger
from app.core.storage import StorageError, storage
from app.core.utils import format_utc8_time

logger = create_logger("notifications")

K_NOTIFICATIONS = "notifications"
K_SITE_NOTICES = "site_notices"
K_NOTICE_READS = "notice_reads"
MAX_NOTIFICATIONS = 100  # 仅约束个人通知；全站公告历史不设截断
_lock = threading.Lock()


def _read_all() -> dict:
    try:
        data = storage.get(K_NOTIFICATIONS)
    except StorageError as e:
        logger.error(f"[错误] 读取站内通知失败: {e}")
        return {}
    return data if isinstance(data, dict) else {}


def _read_key(key: str, expected):
    """读取 KV；类型不符时返回 expected 的同类型空值（不修改存储）"""
    try:
        data = storage.get(key)
    except StorageError as e:
        logger.error(f"[错误] 读取 {key} 失败: {e}")
        return expected()
    return data if isinstance(data, expected) else expected()


def _update(mutate):
    try:
        with _lock:
            with storage.lock(K_NOTIFICATIONS):
                data = _read_all()
                result = mutate(data)
                if not storage.set(K_NOTIFICATIONS, data):
                    return None
                return result
    except StorageError as e:
        logger.error(f"[错误] 更新站内通知失败: {e}")
        return None


def _update_key(key: str, mutate, expected):
    """通用 KV 更新：进程内锁 → 存储锁（与项目写路径锁序一致）"""
    try:
        with _lock:
            with storage.lock(key):
                data = _read_key(key, expected)
                result = mutate(data)
                if not storage.set(key, data):
                    return None
                return result
    except Exception as e:  # 存储异常不打断主流程
        logger.error(f"[错误] 更新 {key} 失败: {e}")
        return None


def _safe_url(url: str) -> str:
    safe_url = (url or "")[:500]
    # 仅站内绝对路径；//host 与 /\host 都会被浏览器解析为站外地址
    if safe_url and (not safe_url.startswith("/") or safe_url[1:2] in ("/", "\\")):
        return ""
    return safe_url


# ---------------------------------------------------------------------------
# 个人通知（原有语义）
# ---------------------------------------------------------------------------
def add(username: str, kind: str, title: str, body: str = "", url: str = "",
        dedupe: str = "") -> dict | None:
    """新增个人通知；相同 dedupe 的未读通知只保留一条。"""
    if not username:
        return None
    item = {
        "id": secrets.token_hex(8),
        "kind": (kind or "system")[:32],
        "title": (title or "")[:200],
        "body": (body or "")[:1000],
        "url": _safe_url(url),
        "dedupe": (dedupe or "")[:200],
        "read": False,
        "created_at": time.time(),
    }

    def _mutate(data):
        items = data.get(username)
        if not isinstance(items, list):
            items = []
        if item["dedupe"]:
            for existing in items:
                if (isinstance(existing, dict) and not existing.get("read")
                        and existing.get("dedupe") == item["dedupe"]):
                    return dict(existing)
        items.insert(0, item)
        data[username] = items[:MAX_NOTIFICATIONS]
        return dict(item)

    return _update(_mutate)


# ---------------------------------------------------------------------------
# 全站公告（仅超级管理员通过管理端发布/撤回）
# ---------------------------------------------------------------------------
def publish_notice(publisher: str, title: str, body: str = "",
                   url: str = "") -> dict | None:
    """发布一条全站公告：追加新记录，不覆盖、不去重、不截断历史。"""
    if not publisher or not (title or "").strip():
        return None
    item = {
        "id": secrets.token_hex(8),
        "kind": "site",
        "title": title.strip()[:200],
        "body": (body or "")[:1000],
        "url": _safe_url(url),
        "publisher": publisher,
        "created_at": time.time(),
        "withdrawn": False,
        "withdrawn_at": 0,
    }

    def _mutate(items):
        items.insert(0, item)
        return dict(item)

    return _update_key(K_SITE_NOTICES, _mutate, list)


def withdraw_notice(notice_id: str) -> bool:
    """撤回公告：只改公告状态，不对每个用户写数据；撤回后对所有用户不可见。"""
    if not notice_id:
        return False
    found = {"ok": False}

    def _mutate(items):
        for item in items:
            if isinstance(item, dict) and item.get("id") == notice_id:
                item["withdrawn"] = True
                item["withdrawn_at"] = time.time()
                found["ok"] = True
                break
        return True

    return _update_key(K_SITE_NOTICES, _mutate, list) is not None and found["ok"]


def notice_payload(item: dict) -> dict:
    created = item.get("created_at") or 0
    return {
        "id": item.get("id") or "",
        "kind": "site",
        "title": item.get("title") or "",
        "body": item.get("body") or "",
        "url": item.get("url") or "",
        "publisher": item.get("publisher") or "",
        "created_at": created,
        "time_text": format_utc8_time(created),
        "withdrawn": bool(item.get("withdrawn")),
        "withdrawn_at": item.get("withdrawn_at") or 0,
    }


def list_site_notices(include_withdrawn: bool = True) -> list[dict]:
    """管理端用：全部公告（含已撤回），按发布时间倒序。"""
    items = [notice_payload(i) for i in _read_key(K_SITE_NOTICES, list)
             if isinstance(i, dict)]
    if not include_withdrawn:
        items = [i for i in items if not i["withdrawn"]]
    items.sort(key=lambda i: i["created_at"], reverse=True)
    return items


def _site_items_for_user(username: str) -> list[dict]:
    reads = _read_key(K_NOTICE_READS, dict).get(username)
    read_ids = set(reads) if isinstance(reads, (list, tuple, set)) else set()
    items = []
    for notice in _read_key(K_SITE_NOTICES, list):
        if not isinstance(notice, dict) or notice.get("withdrawn"):
            continue
        payload = notice_payload(notice)
        payload["read"] = payload["id"] in read_ids
        items.append(payload)
    return items


# ---------------------------------------------------------------------------
# 用户侧合并视图
# ---------------------------------------------------------------------------
def list_for_user(username: str) -> list[dict]:
    """个人通知 + 未撤回的全站公告，按发布时间从新到旧。"""
    items: list[dict] = []
    for item in _read_all().get(username, []):
        if not isinstance(item, dict):
            continue
        item = dict(item)
        item.setdefault("time_text", format_utc8_time(
            item.get("created_at") or item.get("time")))
        items.append(item)
    items.extend(_site_items_for_user(username))
    items.sort(key=lambda i: i.get("created_at") or i.get("time") or 0, reverse=True)
    return items


def unread_count(username: str) -> int:
    return sum(1 for item in list_for_user(username) if not item.get("read"))


def mark_read(username: str, notification_id: str) -> bool:
    """标记已读：先找个人通知，再找全站公告的已读集合。"""
    found = {"ok": False}

    def _mutate(data):
        for item in data.get(username, []):
            if isinstance(item, dict) and item.get("id") == notification_id:
                item["read"] = True
                found["ok"] = True
                break
        return True

    if _update(_mutate) is not None and found["ok"]:
        return True

    if not any(i.get("id") == notification_id and not i.get("withdrawn")
               for i in _read_key(K_SITE_NOTICES, list) if isinstance(i, dict)):
        return False

    def _mutate_reads(data):
        current = data.get(username)
        ids = set(current) if isinstance(current, (list, tuple, set)) else set()
        ids.add(notification_id)
        data[username] = sorted(ids)
        return True

    return _update_key(K_NOTICE_READS, _mutate_reads, dict) is not None


def mark_all_read(username: str) -> bool:
    """全部已读：个人通知置位 + 当前未撤回公告 ID 写入已读集合。"""
    def _mutate(data):
        for item in data.get(username, []):
            if isinstance(item, dict):
                item["read"] = True
        return True

    personal_ok = _update(_mutate) is not None
    current_ids = [i.get("id") for i in _read_key(K_SITE_NOTICES, list)
                   if isinstance(i, dict) and not i.get("withdrawn") and i.get("id")]

    def _mutate_reads(data):
        current = data.get(username)
        ids = set(current) if isinstance(current, (list, tuple, set)) else set()
        ids.update(current_ids)
        data[username] = sorted(ids)
        return True

    reads_ok = _update_key(K_NOTICE_READS, _mutate_reads, dict) is not None
    return personal_ok and reads_ok


def rename_user_notifications(old: str, new: str) -> bool:
    """改名迁移：个人通知与全站公告已读集合一起搬。"""
    def _mutate(data):
        if old in data:
            existing = data.pop(old)
            if new in data:
                data[new] = list(existing) + list(data[new])
            else:
                data[new] = existing
        return True

    personal_ok = _update(_mutate) is not None

    def _migrate_reads(data):
        if old in data:
            old_ids = data.pop(old)
            current = data.get(new)
            ids = set(current) if isinstance(current, (list, tuple, set)) else set()
            if isinstance(old_ids, (list, tuple, set)):
                ids.update(old_ids)
            data[new] = sorted(ids)
        return True

    reads_ok = _update_key(K_NOTICE_READS, _migrate_reads, dict) is not None
    return personal_ok and reads_ok
