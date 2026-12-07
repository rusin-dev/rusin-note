"""笔记操作、校验、统计、随机 ID 与过期笔记清理（存储后端无关）"""
import re
import secrets
import time
from threading import Lock

from app.core import config
from app.core.folders import delete_note_folder
from app.core.logger import create_logger
from app.core.pins import delete_note_pins
from app.core.storage import StorageError, storage, title_from_content
from app.core.store import count_benben_posts, get_user_count
from app.core.tags import delete_note_tags
from app.core.visibility import delete_note_visibility

logger = create_logger("notes")

# 禁止的笔记ID：与 /user/<u>/<name>、/admin/features 等固定路由冲突
FORBIDDEN_NOTE_IDS = {"user", "world", "shares", "login", "register",
                      "refs", "images", "attachments",
                      "settings", "export", "import", "admin"}

# 保留用户名：与固定路由或 notes/ 目录冲突；public 亦是公开笔记命名空间
RESERVED_USERNAMES = {"register", "login", "logout", "count", "disclaimer",
                      "favicon", "share", "shares", "world", "user", "new", "md",
                      "public", "benben", "admin"}


# ---------- 校验 ----------
def is_admin_username(username: str) -> bool:
    """用户名（大小写不敏感）是否在功能开关管理员列表中。"""
    lowered = (username or "").lower()
    return any(isinstance(u, str) and u.lower() == lowered
               for u in config.ADMIN_USERS)


def validate_username(username: str) -> bool:
    if not username or len(username) > config.MAX_USERNAME_LENGTH:
        return False
    if username.lower() in RESERVED_USERNAMES:
        return False
    # 管理员用户名禁止公开注册/改名占用，避免抢注后直接获得管理权限
    if is_admin_username(username):
        return False
    return bool(re.match(r'^[a-zA-Z0-9_\-]+$', username))


def validate_note_id(note_id: str) -> bool:
    if note_id in FORBIDDEN_NOTE_IDS:
        return False
    if not isinstance(note_id, str) or len(note_id) > config.MAX_NOTE_ID_LENGTH:
        return False
    return bool(re.match(r'^[a-zA-Z0-9_\-]+$', note_id))


# ---------- 笔记读写 ----------
def validate_namespace(username: str) -> bool:
    """校验「笔记命名空间」是否可落盘 —— 与 ``validate_username`` 语义不同。

    ``validate_username`` 管的是「这个名字能否被注册/改成」，因此会拒绝保留名与
    管理员名（防抢注管理员账号）；但管理员本人是合法登录账号，其笔记必须能读写，
    否则保存时会被 write_note 静默判为非法而返回 500「保存失败」（曾复现：
    管理员登录后任何笔记都存不进去，列表恒为空）。
    """
    if username == "public":  # 公开笔记命名空间
        return True
    if not username or len(username) > config.MAX_USERNAME_LENGTH:
        return False
    if username.lower() in RESERVED_USERNAMES:
        return False
    return bool(re.match(r'^[a-zA-Z0-9_\-]+$', username))


def validate_username_namespace(username: str) -> bool:
    """原仓旧 Jinja 视图/测试兼容入口（v2.0 内核里没有这个函数）。

    v2.0 的 ``validate_namespace`` 会拒绝保留名；但管理员名即使与保留名重叠，
    也必须能作为已存在账号的命名空间使用，否则旧 UI 的测试与回退路径会失败。
    """
    if is_admin_username(username):
        if not username or len(username) > config.MAX_USERNAME_LENGTH:
            return False
        return bool(re.match(r'^[a-zA-Z0-9_\-]+$', username))
    return validate_namespace(username)


# public（公开笔记命名空间）与 _orgs/<org_name>（组织笔记）不是用户账号但需放行
def _namespace_ok(username: str) -> bool:
    if username == "public":
        return True
    if username.startswith("_orgs/"):
        org_name = username[len("_orgs/"):]
        return bool(re.match(r'^[a-zA-Z0-9_\-]+$', org_name))
    return validate_namespace(username)


def read_note(username: str, note_id: str) -> str:
    if not _namespace_ok(username) or not validate_note_id(note_id):
        return ""
    try:
        content = storage.read_note(username, note_id)
    except StorageError:
        return ""
    return content or ""


def note_exists(username: str, note_id: str) -> bool:
    """笔记是否存在（空内容等价于不存在：写入空串即删除）"""
    if not _namespace_ok(username) or not validate_note_id(note_id):
        return False
    try:
        return storage.read_note(username, note_id) is not None
    except StorageError:
        return False


# 按笔记隔离的写入锁（进程内互斥，保证同一笔记的保存顺序，避免慢写入覆盖新写入）
_note_locks_guard = Lock()
_note_locks: dict[str, Lock] = {}


def _get_note_lock(username: str, note_id: str) -> Lock:
    key = f"{username}:{note_id}"
    with _note_locks_guard:
        lock = _note_locks.get(key)
        if lock is None:
            lock = Lock()
            _note_locks[key] = lock
        return lock


def write_note(username: str, note_id: str, content: str, cascade: bool = True,
               origin: str = "user") -> bool:
    """写入笔记；content 为空串表示删除。

    cascade=False 跳过分享/评论级联：改名流程会按旧用户名删除笔记副本，而此时
    分享/评论尚未迁移，级联会把待迁移的数据一起删掉（见 user.service._delete_notes）。
    origin="gitee" 标记同步回写，避免再次进入同步队列。
    """
    if not _namespace_ok(username) or not validate_note_id(note_id):
        # 静默返回 False 曾让 500 只能看到「保存失败」而查不到原因，这里必须留痕
        logger.warning("[错误] 拒绝写入笔记：命名空间或笔记 ID 非法 user=%r note=%r",
                       username, note_id)
        return False
    with _get_note_lock(username, note_id):
        try:
            ok = storage.write_note(username, note_id, content)
        except StorageError as e:
            logger.error(f"[错误] 保存笔记 {username}/{note_id} 失败: {e}")
            return False
    # 空内容即删除（视图与过期清理都走这里），同步清掉标签、文件夹归属、置顶、公开状态与分享
    if ok and not content:
        delete_note_tags(username, note_id)
        delete_note_folder(username, note_id)
        delete_note_pins(username, note_id)
        delete_note_visibility(username, note_id)
        if cascade:
            # 分享必须级联删除：可编辑分享链接会把访客内容写回，复活已删笔记
            from app.core.store import delete_comments_for_note, delete_shares_for_note
            delete_shares_for_note(username, note_id)
            delete_comments_for_note(username, note_id)
    if ok:
        from app.core.sync_hooks import emit
        emit(username, note_id, not bool(content), origin)
    return ok


def get_note_mtime(username: str, note_id: str):
    """返回笔记最后修改时间（epoch 秒），笔记不存在或读取失败时返回 None"""
    if not _namespace_ok(username) or not validate_note_id(note_id):
        return None
    try:
        return storage.note_mtime(username, note_id)
    except StorageError:
        return None


def list_user_notes(username: str) -> list[str]:
    if not _namespace_ok(username):
        return []
    try:
        return [nid for nid in storage.list_notes(username) if validate_note_id(nid)]
    except StorageError:
        return []


def list_user_notes_detailed(username: str) -> list[dict]:
    """返回用户笔记的元数据列表 [{id, size, mtime(, title)}]，按修改时间倒序。

    走统一数据接口 ``storage.list_notes_detailed``：SQLite 后端单次索引查询
    即可拿到全部列表页所需元数据，避免逐篇查询/读取内容。
    """
    if not _namespace_ok(username):
        return []
    try:
        rows = storage.list_notes_detailed(username)
    except StorageError:
        return []
    return [row for row in rows if validate_note_id(row.get("id", ""))]


# ---------- 快捷引用（#87：GitHub Issues 风格的 # 引用） ----------
def note_title(username: str, note_id: str) -> str:
    """返回笔记首行标题预览（走统一数据接口；SQLite 后端直接查索引，
    不读取内容文件），读取失败或笔记不存在返回空串。"""
    if not _namespace_ok(username) or not validate_note_id(note_id):
        return ""
    try:
        return storage.note_title(username, note_id)
    except StorageError:
        return ""


def search_user_notes(username: str, query: str) -> list[dict]:
    """快捷引用搜索：按修改时间倒序检索用户笔记，ID 或首行标题包含 query
    （大小写不敏感）即命中，返回 [{"id", "title", "mtime"}]，最多
    config.NOTE_REF_SEARCH_LIMIT 条、扫描 config.NOTE_REF_SCAN_LIMIT 篇。

    query 为空时返回最近编辑的笔记（对应只输入 # 还没打字的情况）。
    走统一数据接口 ``storage.search_notes``：SQLite 后端基于索引检索，
    无需读取内容文件；其它后端退化为逐篇读取。
    """
    from app.core import config
    if not _namespace_ok(username):
        return []
    try:
        return storage.search_notes(
            username, query,
            limit=config.NOTE_REF_SEARCH_LIMIT,
            scan_limit=config.NOTE_REF_SCAN_LIMIT,
        )
    except StorageError:
        return []


# ---------- 统计 ----------
# 结果缓存 TTL 30 秒，避免每次 /count 全量遍历
STATS_CACHE_TTL = 30
_stats_cache = None
_stats_cache_time = 0.0


def get_stats():
    """返回 (public_count, public_size, private_count, private_size, user_count, benben_count)"""
    global _stats_cache, _stats_cache_time
    now = time.time()
    if _stats_cache is not None and now - _stats_cache_time < STATS_CACHE_TTL:
        return _stats_cache

    public_count = 0
    public_size = 0
    private_count = 0
    private_size = 0

    try:
        public_count, public_size, private_count, private_size = storage.notes_stats()
    except StorageError:
        pass

    result = (public_count, public_size, private_count, private_size,
              get_user_count(), count_benben_posts())
    _stats_cache = result
    _stats_cache_time = now
    return result


# ---------- 随机ID生成 ----------
def generate_random_id() -> str:
    while True:
        rid = ''.join(secrets.choice(config.ID_CHARSET) for _ in range(config.ID_LENGTH))
        if rid not in FORBIDDEN_NOTE_IDS:
            return rid


def generate_unique_note_id(username: str) -> str:
    """生成该用户命名空间下未被占用的笔记 ID（/new 用，防覆盖既有笔记）。"""
    while True:
        rid = generate_random_id()
        if not note_exists(username, rid):
            return rid


# ---------- 过期笔记清除（超出保存时间的剪贴板自动删除） ----------
def purge_expired_notes() -> int:
    """删除最后修改时间超过 NOTE_EXPIRATION_SECONDS 的笔记，返回删除数量（仅在启用时生效）"""
    if not config.NOTE_EXPIRATION_ENABLED:
        return 0
    cutoff = time.time() - config.NOTE_EXPIRATION_SECONDS
    removed = 0
    try:
        for username, note_id in storage.iter_all_notes():
            mtime = get_note_mtime(username, note_id)
            if mtime is not None and mtime < cutoff:
                if write_note(username, note_id, ""):
                    removed += 1
    except StorageError:
        pass
    if removed:
        logger.info(f"[清理] 已清除 {removed} 个过期笔记（保存超过 {config.NOTE_EXPIRATION_HOURS} 小时）")
    return removed


def note_cleanup_loop():
    """后台线程：定时清除过期笔记"""
    while True:
        time.sleep(config.NOTE_CLEANUP_INTERVAL)
        try:
            purge_expired_notes()
        except Exception as e:
            logger.error(f"[错误] 过期笔记清理失败: {e}")