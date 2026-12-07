"""笔记「公开可见」存储：内存缓存 + 统一存储层（file / memory / upstash / postgres）

公开可见性与笔记本体分离，存通用 KV 键 note_visibility（file 后端即
note_visibility.json）：{username: {note_id: published_at}}。值为首次公开的
时间戳（epoch 秒），公开列表据此倒序；重复保存不会刷新该时间。

语义上与分享链接的区别：分享链接靠不可猜的 token 当凭据，公开笔记则把
``/p/<用户>/<笔记ID>`` 这个稳定地址直接对匿名访客开放（未登录即可读），
取消公开后立即 404。笔记删除时由 ``notes.write_note`` 钩子清理条目，
用户改名时随 ``user.service`` 迁移。

写路径约定与 store.py / tags.py / folders.py / pins.py 一致：持 threading.Lock
（进程内）+ storage.lock（跨进程/跨实例）的块内重读合并内存缓存，
持久化在锁外执行。
"""
import threading
import time

from app.core.logger import create_logger
from app.core.storage import StorageError, storage

logger = create_logger("visibility")

# 键名（与存储后端的 KV 布局一一对应；file 后端映射 note_visibility.json）
K_VISIBILITY = "note_visibility"

# ---------- 内存缓存 ----------
note_visibility = {}  # 格式: {username: {note_id: published_at}}
visibility_lock = threading.Lock()


def _persist(data: dict) -> bool:
    """将整张公开表写回存储后端（锁外调用）"""
    try:
        return storage.set(K_VISIBILITY, data)
    except StorageError as e:
        logger.error(f"[错误] 存储写入 {K_VISIBILITY} 失败: {e}")
        return False


def _read() -> dict | None:
    try:
        value = storage.get(K_VISIBILITY)
    except StorageError as e:
        logger.error(f"[错误] 存储读取 {K_VISIBILITY} 失败: {e}")
        return None
    return value if isinstance(value, dict) else None


def _read_merge_locked():
    """存储锁保护下重读最新数据并合并进内存缓存（多实例同步）。
    须已持有 visibility_lock 与 storage.lock(K_VISIBILITY)。"""
    data = _read()
    if isinstance(data, dict):
        note_visibility.clear()
        note_visibility.update(data)


def load_note_visibility():
    global _last_reload
    with visibility_lock:
        data = _read()
        if isinstance(data, dict):
            note_visibility.clear()
            note_visibility.update(data)
    _last_reload = time.time()


# 读路径的周期重读：多 worker / 多实例下，公开状态是在别的进程里写的，
# 本进程没有写过就永远不知道（匿名访客的公开发布会随机 404）。与
# store.get_user_count 的做法一致，用几秒的 TTL 让各进程收敛。
_last_reload = 0.0
_RELOAD_INTERVAL = 5.0


def _maybe_reload() -> None:
    """TTL 内不重复读；保证匿名读取看到的是「最近几秒内」的公开状态。"""
    global _last_reload
    now = time.time()
    if now - _last_reload < _RELOAD_INTERVAL:
        return
    _last_reload = now
    data = _read()
    if isinstance(data, dict):
        with visibility_lock:
            note_visibility.clear()
            note_visibility.update(data)


# ---------- 读写接口 ----------
def get_user_public_notes(username: str) -> dict:
    """返回该用户全部公开笔记的拷贝 {note_id: published_at}"""
    _maybe_reload()
    with visibility_lock:
        user = note_visibility.get(username)
        if not isinstance(user, dict):
            return {}
        return {nid: at for nid, at in user.items() if isinstance(at, (int, float))}


def is_note_public(username: str, note_id: str) -> bool:
    """单篇笔记是否已公开（匿名可读）"""
    _maybe_reload()
    with visibility_lock:
        user = note_visibility.get(username)
        return isinstance(user, dict) and note_id in user


def get_published_at(username: str, note_id: str) -> float:
    """笔记首次公开的时间戳；未公开返回 0"""
    return get_user_public_notes(username).get(note_id, 0) or 0


def set_note_public(username: str, note_id: str, public: bool) -> bool:
    """跨实例安全地设置单篇笔记的公开状态，返回是否写入成功。

    已公开的笔记再次公开不会刷新 ``published_at``（公开列表的排序应稳定）。
    """
    try:
        with visibility_lock:
            with storage.lock(K_VISIBILITY):
                _read_merge_locked()
                user = note_visibility.get(username)
                if public:
                    if not isinstance(user, dict):
                        user = {}
                        note_visibility[username] = user
                    if note_id not in user:
                        user[note_id] = time.time()
                elif isinstance(user, dict):
                    user.pop(note_id, None)
                    if not user:
                        note_visibility.pop(username, None)
                return _persist(note_visibility)
    except StorageError as e:
        logger.error(f"[错误] 写入笔记公开状态 {username}/{note_id} 失败: {e}")
        return False


def unpublish_note(username: str, note_id: str) -> bool:
    """取消单篇笔记的公开（条目不存在也算成功）"""
    return set_note_public(username, note_id, False)


def delete_note_visibility(username: str, note_id: str) -> bool:
    """笔记删除时的清理入口（与 tags/folders/pins 的 delete_* 语义一致）"""
    return set_note_public(username, note_id, False)


def public_note_entries(scan_limit: int = 500) -> list[tuple[str, str, float]]:
    """全部公开笔记条目，按公开时间倒序，最多 ``scan_limit`` 条。

    只读内存缓存（公开表整体已加载），供公开列表页做「先排序再读元数据」，
    避免为了一次列表把每篇笔记都读一遍。条目可能指向已删除的笔记（其它
    实例的删除尚未同步），调用方需自行按笔记是否存在过滤。
    """
    entries: list[tuple[str, str, float]] = []
    _maybe_reload()
    with visibility_lock:
        for username, notes in note_visibility.items():
            if not isinstance(notes, dict):
                continue
            for note_id, at in notes.items():
                if isinstance(at, (int, float)):
                    entries.append((username, note_id, float(at)))
    entries.sort(key=lambda item: item[2], reverse=True)
    return entries[:scan_limit]


def rename_user_note_visibility(old: str, new: str) -> bool:
    """把 old 用户的全部公开条目迁移到 new（用户改名用）。无条目视为成功。"""
    try:
        with visibility_lock:
            with storage.lock(K_VISIBILITY):
                _read_merge_locked()
                if old not in note_visibility:
                    return True
                moved = note_visibility.pop(old)
                existing = note_visibility.get(new)
                if isinstance(existing, dict) and isinstance(moved, dict):
                    existing.update(moved)
                else:
                    note_visibility[new] = moved
                return _persist(note_visibility)
    except StorageError as e:
        logger.error(f"[错误] 迁移笔记公开状态 {old} 失败: {e}")
        return False


load_note_visibility()
