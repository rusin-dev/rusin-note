"""统一存储层：sqlite / file / memory / upstash / postgres 五种可插拔后端

为无服务器部署（Vercel / AWS Lambda / Netlify 等）提供不依赖本机磁盘的持久化，
同时为本地/VPS 提供 SQLite 索引 + JSON 内容的高效本地存储：

- sqlite 后端（本地/VPS 默认）：SQLite（`<DATA_DIR>/index.db`）保存笔记/KV/
  图床/附件索引用于快速查找，具体内容以 JSON 落盘到 `<DATA_DIR>/`，见
  `app/storage_sqlite.py`；旧版 file 布局首次启用时自动迁移；
- file 后端：纯 JSON/二进制文件落盘，`RUSIN_STORAGE=file` 时启用（兼容旧部署）；
- upstash 后端：Upstash Redis / Vercel KV 的 REST API（环境变量
  KV_REST_API_URL + KV_REST_API_TOKEN），多实例共享同一份数据，纯 HTTPS 请求，
  不依赖任何驱动，所有支持 Python 的无服务器平台通用；
- postgres 后端：Neon / 任意 PostgreSQL（环境变量 DATABASE_URL，psycopg 驱动），
  Vercel Marketplace 绑定 Neon 后自动注入连接串，零配置切换；
- memory 后端：纯内存，任何平台可用，数据随实例销毁（冷启动清空）。

本模块同时是项目的**统一数据接口**：所有业务模块只通过 `storage` 单例访问
数据，后端可插拔；笔记的列表/元数据/标题检索/统计等公共能力在
`StorageBackend` 基类给出与后端无关的实现，SQLite 后端覆盖为索引查询。

选择优先级（RUSIN_STORAGE 显式指定 > KV 环境变量自动识别 > DATABASE_URL
自动识别 > 无服务器平台默认 memory > 本地默认 sqlite）。
"""
import base64
import json
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import contextmanager
from copy import deepcopy

from app.core.config import SERVERLESS, data_path

try:
    import fcntl  # POSIX 跨进程文件锁
    _HAS_FCNTL = True
except ImportError:
    _HAS_FCNTL = False
    try:
        import msvcrt  # Windows 跨进程文件锁
    except ImportError:
        msvcrt = None

try:
    import psycopg  # postgres 后端（Neon），未安装时其余后端仍可用
    _HAS_PSYCOPG = True
except ImportError:
    psycopg = None
    _HAS_PSYCOPG = False


class StorageError(Exception):
    """后端读写失败（网络错误、超时、锁获取失败等）"""


# ---------- 通用 KV 键（值统一为 JSON 可序列化对象；file 后端映射为同名文件） ----------
KV_FILE_MAP = {
    "users.json": "users.json",
    "sessions.json": "sessions.json",
    "shares.json": "shares.json",
    "benben:posts": "benben.json",
    "comments:all": "comments.json",
    "wiki:pages": "wiki_pages.json",
    "wiki:revisions": "wiki_revisions.json",
    "note_tags": "note_tags.json",
    "note_folders": "note_folders.json",
    "note_pins": "note_pins.json",
    "note_visibility": "note_visibility.json",
    "todos": "todos.json",
    "feature_flags": "feature_flags.json",
    # 第三方登录 / 双因素认证 / 邮箱手机验证
    "oauth_accounts": "oauth_accounts.json",
    "two_factor": "two_factor.json",
    "user_contacts": "user_contacts.json",
    "verification_codes": "verification_codes.json",
    "login_captchas": "login_captchas.json",
    "slide_captchas": "slide_captchas.json",
    "captcha_ip_risk": "captcha_ip_risk.json",
    "captcha_risk_flags": "captcha_risk_flags.json",
    "notifications": "notifications.json",
    # 全站通知：公告本身只存一份，用户侧按 notice_reads 记录已读；撤回只改公告状态
    "site_notices": "site_notices.json",
    "notice_reads": "notice_reads.json",
    "gitee_sync_connections": "gitee_sync_connections.json",
    "gitee_sync_state": "gitee_sync_state.json",
    "gitee_sync_outbox": "gitee_sync_outbox.json",
    "oauth_oidc_clients": "oauth_oidc_clients.json",
    "oauth_oidc_codes": "oauth_oidc_codes.json",
    "oauth_oidc_tokens": "oauth_oidc_tokens.json",
    "oauth_oidc_subjects": "oauth_oidc_subjects.json",
    "oauth_oidc_signing_key": "oauth_oidc_signing_key.json",
    "secret_key": ".secret_key",
    # 组织相关
    "orgs": "orgs.json",
    "org_members": "org_members.json",
    "org_invites": "org_invites.json",
    "org_join_requests": "org_join_requests.json",
    # 笔记标题
    "note_titles": "note_titles.json",
    # 审计日志（管理后台「审计日志」页数据源，见 app/core/audit.py）
    "audit_logs": "audit_logs.json",
}
# .secret_key 存纯文本（非 JSON），兼容旧版
_RAW_TEXT_KEYS = {"secret_key"}

# 笔记键：note:<username>:<note_id>
NOTE_KEY_PREFIX = "note:"
# 图片/附件键前缀（仅 KV 默认实现用 base64 通道；file/postgres 走原生二进制）
IMAGE_KEY_PREFIX = "img:"
ATTACHMENT_KEY_PREFIX = "att:"


def _note_key(username: str, note_id: str) -> str:
    return f"{NOTE_KEY_PREFIX}{username}:{note_id}"


def parse_note_key(key: str):
    """解析笔记键为 (username, note_id)，非法键返回 None"""
    if not key.startswith(NOTE_KEY_PREFIX):
        return None
    rest = key[len(NOTE_KEY_PREFIX):]
    username, sep, note_id = rest.partition(":")
    if not sep or not username or not note_id:
        return None
    return username, note_id


def _json_dumps(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _json_loads(raw: str):
    try:
        return json.loads(raw)
    except (ValueError, TypeError):
        raise StorageError("存储数据损坏（非法 JSON）")


_TITLE_MARKUP_RE = re.compile(r'^(?:#{1,6}\s*|>\s*|[-*+]\s+|\d+[.)]\s+)')


def title_from_content(content: str) -> str:
    """笔记首行去掉常见 Markdown 标记后作为标题预览（最长 80 字符）。

    统一数据接口的一部分：任何后端都能从内容推导标题，SQLite 后端则把
    标题预先写进索引，检索时无需读取内容文件。
    """
    if not content:
        return ""
    first = content.split("\n", 1)[0].strip()
    first = _TITLE_MARKUP_RE.sub('', first)
    return first[:80]


# ==================== 后端基类 ====================
class StorageBackend:
    kind = "abstract"
    persistent = False  # 是否跨重启持久

    def get(self, key: str):
        raise NotImplementedError

    def set(self, key: str, value) -> bool:
        raise NotImplementedError

    def delete(self, key: str) -> bool:
        raise NotImplementedError

    def list_keys(self, prefix: str) -> list:
        raise NotImplementedError

    # ---------- 笔记专用（布局/格式各后端自洽） ----------
    def read_note(self, username: str, note_id: str) -> str | None:
        raise NotImplementedError

    def write_note(self, username: str, note_id: str, content: str) -> bool:
        """content 为空串时删除笔记，否则写入"""
        raise NotImplementedError

    def note_mtime(self, username: str, note_id: str) -> float | None:
        raise NotImplementedError

    def note_size(self, username: str, note_id: str) -> int | None:
        raise NotImplementedError

    def list_notes(self, username: str) -> list:
        raise NotImplementedError

    def iter_all_notes(self):
        """遍历全部笔记，产出 (username, note_id)"""
        raise NotImplementedError

    # ---------- 笔记元数据 / 检索（基类为退化实现，SQLite 覆盖为索引查询） ----------
    def note_title(self, username: str, note_id: str) -> str:
        """返回笔记首行标题（读取失败时为空串）"""
        return title_from_content(self.read_note(username, note_id) or "")

    def list_notes_detailed(self, username: str) -> list:
        """返回该用户全部笔记的元数据 [{id, size, mtime}, ...]。
        基类实现只取大小/时间，不读取内容；SQLite 后端额外附带 title。"""
        rows = []
        for note_id in self.list_notes(username):
            rows.append({
                "id": note_id,
                "size": self.note_size(username, note_id),
                "mtime": self.note_mtime(username, note_id),
            })
        return rows

    def search_notes(self, username: str, query: str = "",
                     limit: int = 8, scan_limit: int = 100) -> list:
        """按修改时间倒序检索用户笔记（ID 或标题包含 query，大小写不敏感）。
        返回 [{"id", "title", "mtime"}]，最多 limit 条、扫描 scan_limit 篇。"""
        rows = self.list_notes_detailed(username)
        rows.sort(key=lambda r: r.get("mtime") or 0, reverse=True)
        needle = (query or "").strip().lower()
        results = []
        for row in rows[:scan_limit]:
            note_id = row["id"]
            title = row.get("title")
            if title is None:
                title = self.note_title(username, note_id)
            if needle and needle not in note_id.lower() and needle not in title.lower():
                continue
            results.append({"id": note_id, "title": title, "mtime": row.get("mtime") or 0})
            if len(results) >= limit:
                break
        return results

    def notes_stats(self) -> tuple:
        """返回 (public_count, public_size, private_count, private_size)。"""
        public_count = public_size = private_count = private_size = 0
        for username, note_id in self.iter_all_notes():
            size = self.note_size(username, note_id) or 0
            if username == "public":
                public_count += 1
                public_size += size
            else:
                private_count += 1
                private_size += size
        return public_count, public_size, private_count, private_size

    # ---------- 图片专用（基类默认 base64 进 KV；file/postgres 覆盖为原生二进制） ----------
    def _image_key(self, username: str, image_id: str) -> str:
        return f"{IMAGE_KEY_PREFIX}{username}:{image_id}"

    def write_image(self, username: str, image_id: str, data: bytes) -> bool:
        payload = {
            "d": base64.b64encode(bytes(data)).decode("ascii"),
            "t": time.time(),
            "s": len(data),
        }
        return self.set(self._image_key(username, image_id), payload)

    def read_image(self, username: str, image_id: str) -> bytes | None:
        payload = self.get(self._image_key(username, image_id))
        if not isinstance(payload, dict) or not isinstance(payload.get("d"), str):
            return None
        try:
            return base64.b64decode(payload["d"])
        except (ValueError, TypeError):
            return None

    def delete_image(self, username: str, image_id: str) -> bool:
        return self.delete(self._image_key(username, image_id))

    def image_mtime(self, username: str, image_id: str) -> float | None:
        payload = self.get(self._image_key(username, image_id))
        t = payload.get("t") if isinstance(payload, dict) else None
        return t if isinstance(t, (int, float)) else None

    def image_size(self, username: str, image_id: str) -> int | None:
        payload = self.get(self._image_key(username, image_id))
        s = payload.get("s") if isinstance(payload, dict) else None
        return s if isinstance(s, int) else None

    def list_images(self, username: str) -> list:
        prefix = f"{IMAGE_KEY_PREFIX}{username}:"
        ids = []
        for key in self.list_keys(prefix):
            image_id = key[len(prefix):]
            if image_id:
                ids.append(image_id)
        return ids

    def image_usage(self, username: str) -> int:
        """该用户图片总字节数（配额计算用）"""
        total = 0
        for image_id in self.list_images(username):
            size = self.image_size(username, image_id)
            if size:
                total += size
        return total

    # ---------- 附件专用（基类默认 base64 进 KV；file/postgres 覆盖为原生二进制） ----------
    def _attachment_key(self, username: str, attachment_id: str) -> str:
        return f"{ATTACHMENT_KEY_PREFIX}{username}:{attachment_id}"

    def write_attachment(self, username: str, attachment_id: str, data: bytes,
                         filename: str = "", content_type: str = "application/octet-stream") -> bool:
        payload = {
            "d": base64.b64encode(bytes(data)).decode("ascii"),
            "t": time.time(),
            "s": len(data),
            "n": filename,
            "c": content_type,
        }
        return self.set(self._attachment_key(username, attachment_id), payload)

    def read_attachment(self, username: str, attachment_id: str) -> bytes | None:
        payload = self.get(self._attachment_key(username, attachment_id))
        if not isinstance(payload, dict) or not isinstance(payload.get("d"), str):
            return None
        try:
            return base64.b64decode(payload["d"])
        except (ValueError, TypeError):
            return None

    def read_attachment_meta(self, username: str, attachment_id: str) -> dict | None:
        """读取附件元数据（filename, content_type, mtime, size）"""
        payload = self.get(self._attachment_key(username, attachment_id))
        if not isinstance(payload, dict):
            return None
        return {
            "filename": payload.get("n", ""),
            "content_type": payload.get("c", "application/octet-stream"),
            "mtime": payload.get("t"),
            "size": payload.get("s"),
        }

    def delete_attachment(self, username: str, attachment_id: str) -> bool:
        return self.delete(self._attachment_key(username, attachment_id))

    def attachment_mtime(self, username: str, attachment_id: str) -> float | None:
        payload = self.get(self._attachment_key(username, attachment_id))
        t = payload.get("t") if isinstance(payload, dict) else None
        return t if isinstance(t, (int, float)) else None

    def attachment_size(self, username: str, attachment_id: str) -> int | None:
        payload = self.get(self._attachment_key(username, attachment_id))
        s = payload.get("s") if isinstance(payload, dict) else None
        return s if isinstance(s, int) else None

    def list_attachments(self, username: str) -> list:
        prefix = f"{ATTACHMENT_KEY_PREFIX}{username}:"
        ids = []
        for key in self.list_keys(prefix):
            attachment_id = key[len(prefix):]
            if attachment_id:
                ids.append(attachment_id)
        return ids

    def attachment_usage(self, username: str) -> int:
        """该用户附件总字节数（配额计算用）"""
        total = 0
        for attachment_id in self.list_attachments(username):
            size = self.attachment_size(username, attachment_id)
            if size:
                total += size
        return total

    # ---------- 跨进程/跨实例互斥 ----------
    @contextmanager
    def lock(self, name: str):
        raise NotImplementedError


# ==================== file 后端（原有磁盘布局：users.json / notes/<user>/<id>.txt 等） ====================
class FileBackend(StorageBackend):
    kind = "file"
    persistent = True

    def _kv_path(self, key: str) -> str | None:
        rel = KV_FILE_MAP.get(key)
        if rel is None:
            return None
        return data_path(rel)

    def get(self, key: str):
        path = self._kv_path(key)
        if path is None:
            return None
        if not os.path.exists(path):
            return None
        try:
            with open(path, "r", encoding="utf-8") as f:
                raw = f.read()
        except (IOError, OSError):
            return None
        if key in _RAW_TEXT_KEYS:
            return raw
        return _json_loads(raw)

    def set(self, key: str, value) -> bool:
        path = self._kv_path(key)
        if path is None:
            return False
        raw = value if key in _RAW_TEXT_KEYS else _json_dumps(value)
        temp_path = f"{path}.{os.getpid()}.tmp"
        try:
            with open(temp_path, "w", encoding="utf-8") as f:
                f.write(raw)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temp_path, path)
            return True
        except (IOError, OSError):
            try:
                if os.path.exists(temp_path):
                    os.remove(temp_path)
            except OSError:
                pass
            return False

    def delete(self, key: str) -> bool:
        path = self._kv_path(key)
        if path is None:
            return False
        try:
            if os.path.exists(path):
                os.remove(path)
            return True
        except OSError:
            return False

    def list_keys(self, prefix: str) -> list:
        return [k for k in KV_FILE_MAP if k.startswith(prefix) and os.path.exists(self._kv_path(k))]

    # ---------- 笔记：notes/<user>/<id>.txt（纯文本，mtime 来自文件系统） ----------
    def _note_path(self, username: str, note_id: str) -> str:
        return data_path("notes", username, f"{note_id}.txt")

    def read_note(self, username: str, note_id: str) -> str | None:
        try:
            with open(self._note_path(username, note_id), "r", encoding="utf-8") as f:
                return f.read()
        except FileNotFoundError:
            return None
        except (IOError, OSError):
            return None

    def write_note(self, username: str, note_id: str, content: str) -> bool:
        path = self._note_path(username, note_id)
        if content == "":
            try:
                if os.path.exists(path):
                    os.remove(path)
                return True
            except FileNotFoundError:
                return True
            except OSError:
                return False
        os.makedirs(os.path.dirname(path), exist_ok=True)
        temp_path = f"{path}.{os.getpid()}.tmp"
        try:
            with open(temp_path, "w", encoding="utf-8") as f:
                f.write(content)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temp_path, path)
            return True
        except (IOError, OSError):
            try:
                if os.path.exists(temp_path):
                    os.remove(temp_path)
            except OSError:
                pass
            return False

    def note_mtime(self, username: str, note_id: str) -> float | None:
        try:
            return os.path.getmtime(self._note_path(username, note_id))
        except (IOError, OSError):
            return None

    def note_size(self, username: str, note_id: str) -> int | None:
        try:
            return os.path.getsize(self._note_path(username, note_id))
        except (IOError, OSError):
            return None

    def list_notes(self, username: str) -> list:
        user_dir = data_path("notes", username)
        if not os.path.isdir(user_dir):
            return []
        notes = []
        try:
            for fname in os.listdir(user_dir):
                if fname.endswith(".txt"):
                    notes.append(fname[:-4])
        except OSError:
            return []
        return notes

    def iter_all_notes(self):
        base = data_path("notes")
        if not os.path.isdir(base):
            return
        for username in os.listdir(base):
            user_dir = os.path.join(base, username)
            if not os.path.isdir(user_dir):
                continue
            for fname in os.listdir(user_dir):
                if fname.endswith(".txt"):
                    yield username, fname[:-4]

    # ---------- 图片：images/<user>/<id>（二进制原子写，mtime/size 来自文件系统） ----------
    def _image_path(self, username: str, image_id: str) -> str:
        return data_path("images", username, image_id)

    def read_image(self, username: str, image_id: str) -> bytes | None:
        try:
            with open(self._image_path(username, image_id), "rb") as f:
                return f.read()
        except (FileNotFoundError, IOError, OSError):
            return None

    def write_image(self, username: str, image_id: str, data: bytes) -> bool:
        path = self._image_path(username, image_id)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        temp_path = f"{path}.{os.getpid()}.tmp"
        try:
            with open(temp_path, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temp_path, path)
            return True
        except (IOError, OSError):
            try:
                if os.path.exists(temp_path):
                    os.remove(temp_path)
            except OSError:
                pass
            return False

    def delete_image(self, username: str, image_id: str) -> bool:
        try:
            os.remove(self._image_path(username, image_id))
            return True
        except FileNotFoundError:
            return True
        except OSError:
            return False

    def image_mtime(self, username: str, image_id: str) -> float | None:
        try:
            return os.path.getmtime(self._image_path(username, image_id))
        except (IOError, OSError):
            return None

    def image_size(self, username: str, image_id: str) -> int | None:
        try:
            return os.path.getsize(self._image_path(username, image_id))
        except (IOError, OSError):
            return None

    def list_images(self, username: str) -> list:
        user_dir = data_path("images", username)
        if not os.path.isdir(user_dir):
            return []
        try:
            return [f for f in os.listdir(user_dir) if "." in f]
        except OSError:
            return []

    # ---------- 附件：attachments/<user>/<id>（二进制文件 + .meta.json 元数据） ----------
    def _attachment_path(self, username: str, attachment_id: str) -> str:
        return data_path("attachments", username, attachment_id)

    def _attachment_meta_path(self, username: str, attachment_id: str) -> str:
        return data_path("attachments", username, f"{attachment_id}.meta.json")

    def write_attachment(self, username: str, attachment_id: str, data: bytes,
                         filename: str = "", content_type: str = "application/octet-stream") -> bool:
        path = self._attachment_path(username, attachment_id)
        meta_path = self._attachment_meta_path(username, attachment_id)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        temp_path = f"{path}.{os.getpid()}.tmp"
        try:
            with open(temp_path, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temp_path, path)
            # 写入元数据
            meta = {"n": filename, "c": content_type, "t": time.time(), "s": len(data)}
            with open(meta_path, "w", encoding="utf-8") as f:
                json.dump(meta, f, ensure_ascii=False)
            return True
        except (IOError, OSError):
            try:
                if os.path.exists(temp_path):
                    os.remove(temp_path)
            except OSError:
                pass
            return False

    def read_attachment(self, username: str, attachment_id: str) -> bytes | None:
        try:
            with open(self._attachment_path(username, attachment_id), "rb") as f:
                return f.read()
        except (FileNotFoundError, IOError, OSError):
            return None

    def read_attachment_meta(self, username: str, attachment_id: str) -> dict | None:
        meta_path = self._attachment_meta_path(username, attachment_id)
        if not os.path.exists(meta_path):
            # 尝试从文件属性构建基础元数据
            path = self._attachment_path(username, attachment_id)
            if not os.path.exists(path):
                return None
            try:
                return {
                    "filename": attachment_id,
                    "content_type": "application/octet-stream",
                    "mtime": os.path.getmtime(path),
                    "size": os.path.getsize(path),
                }
            except (IOError, OSError):
                return None
        try:
            with open(meta_path, "r", encoding="utf-8") as f:
                meta = json.load(f)
            return {
                "filename": meta.get("n", attachment_id),
                "content_type": meta.get("c", "application/octet-stream"),
                "mtime": meta.get("t"),
                "size": meta.get("s"),
            }
        except (IOError, OSError, ValueError):
            return None

    def delete_attachment(self, username: str, attachment_id: str) -> bool:
        try:
            path = self._attachment_path(username, attachment_id)
            meta_path = self._attachment_meta_path(username, attachment_id)
            if os.path.exists(path):
                os.remove(path)
            if os.path.exists(meta_path):
                os.remove(meta_path)
            return True
        except FileNotFoundError:
            return True
        except OSError:
            return False

    def attachment_mtime(self, username: str, attachment_id: str) -> float | None:
        try:
            return os.path.getmtime(self._attachment_path(username, attachment_id))
        except (IOError, OSError):
            return None

    def attachment_size(self, username: str, attachment_id: str) -> int | None:
        try:
            return os.path.getsize(self._attachment_path(username, attachment_id))
        except (IOError, OSError):
            return None

    def list_attachments(self, username: str) -> list:
        user_dir = data_path("attachments", username)
        if not os.path.isdir(user_dir):
            return []
        try:
            # 只返回实际附件文件，排除 .meta.json 文件
            return [f for f in os.listdir(user_dir) if "." in f and not f.endswith(".meta.json")]
        except OSError:
            return []

    # ---------- 锁：fcntl/msvcrt 跨进程文件锁 ----------
    _LOCK_WAIT_SECONDS = 15.0     # 与 upstash / postgres 锁的等待上限一致
    _LOCK_RETRY_INTERVAL = 0.05

    @contextmanager
    def lock(self, name: str):
        lock_path = data_path(name.replace("/", "_").replace(":", "_") + ".lock")
        try:
            fh = open(lock_path, "a+b")
        except OSError as e:
            raise StorageError(f"无法打开锁文件 {name}: {e}")
        acquired = False
        try:
            deadline = time.monotonic() + self._LOCK_WAIT_SECONDS
            while True:
                try:
                    if _HAS_FCNTL:
                        # 非阻塞 + 有界轮询：阻塞 flock 会让卡死的写入者拖住整个 worker
                        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                        acquired = True
                    elif msvcrt is not None:
                        fh.seek(0)
                        if fh.read(1) == b"":
                            fh.write(b"\0")
                            fh.flush()
                        fh.seek(0)
                        # LK_LOCK 重试后抛 OSError 而非 StorageError，上层只捕 StorageError
                        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                        acquired = True
                    else:
                        # 无跨进程锁能力的平台：退化为仅进程内互斥
                        pass
                except OSError as e:
                    if time.monotonic() >= deadline:
                        raise StorageError(f"获取文件锁超时: {name}") from e
                    time.sleep(self._LOCK_RETRY_INTERVAL)
                    continue
                break
            yield
        finally:
            if acquired:
                try:
                    if _HAS_FCNTL:
                        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
                    elif msvcrt is not None:
                        fh.seek(0)
                        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                except Exception:
                    pass
            fh.close()


# ==================== memory 后端（纯内存，重启清空） ====================
class MemoryBackend(StorageBackend):
    kind = "memory"
    persistent = False

    def __init__(self):
        self._data = {}
        self._guard = threading.Lock()
        self._locks: dict[str, threading.Lock] = {}

    def get(self, key: str):
        # 深拷贝：调用方可能原地修改返回值，不能共享引用
        with self._guard:
            value = self._data.get(key)
            return deepcopy(value) if value is not None else None

    def set(self, key: str, value) -> bool:
        with self._guard:
            self._data[key] = deepcopy(value)
        return True

    def delete(self, key: str) -> bool:
        with self._guard:
            return self._data.pop(key, None) is not None

    def list_keys(self, prefix: str) -> list:
        with self._guard:
            return [k for k in self._data if k.startswith(prefix)]

    # ---------- 笔记：note:<user>:<id> → {"content", "mtime"} ----------
    def read_note(self, username: str, note_id: str) -> str | None:
        val = self.get(_note_key(username, note_id))
        if isinstance(val, dict):
            content = val.get("content")
            return content if isinstance(content, str) else None
        return None

    def write_note(self, username: str, note_id: str, content: str) -> bool:
        key = _note_key(username, note_id)
        if content == "":
            return self.delete(key)
        return self.set(key, {"content": content, "mtime": time.time()})

    def note_mtime(self, username: str, note_id: str) -> float | None:
        val = self.get(_note_key(username, note_id))
        if isinstance(val, dict):
            mtime = val.get("mtime")
            return mtime if isinstance(mtime, (int, float)) else None
        return None

    def note_size(self, username: str, note_id: str) -> int | None:
        val = self.get(_note_key(username, note_id))
        if isinstance(val, dict):
            content = val.get("content")
            if isinstance(content, str):
                return len(content.encode("utf-8"))
        return None

    def list_notes(self, username: str) -> list:
        prefix = f"{NOTE_KEY_PREFIX}{username}:"
        return [key[len(prefix):] for key in self.list_keys(prefix)]

    def iter_all_notes(self):
        for key in self.list_keys(NOTE_KEY_PREFIX):
            parsed = parse_note_key(key)
            if parsed:
                yield parsed

    # ---------- 锁：进程内线程锁 ----------
    @contextmanager
    def lock(self, name: str):
        with self._guard:
            lock = self._locks.get(name)
            if lock is None:
                lock = threading.Lock()
                self._locks[name] = lock
        with lock:
            yield


# ==================== upstash 后端（REST API，纯标准库；键加 "rusin:" 前缀防冲突） ====================
class UpstashBackend(StorageBackend):
    kind = "upstash"
    persistent = True
    KEY_PREFIX = "rusin:"
    _LOCK_TTL = 10          # 锁自动过期秒数，防崩溃死锁
    _LOCK_WAIT = 15         # 获取锁最长等待秒数

    def __init__(self, base_url: str, token: str):
        if not base_url or not token:
            raise StorageError("Upstash 后端需要 KV_REST_API_URL 与 KV_REST_API_TOKEN")
        self._base = base_url.rstrip("/")
        self._token = token
        self._headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }

    def _key(self, key: str) -> str:
        return self.KEY_PREFIX + key

    def _request(self, method: str, path: str, body=None, timeout: float = 10.0):
        """执行 Upstash REST 命令，返回响应中的 result 字段（可能为 None）"""
        url = f"{self._base}/{path}"
        data = None
        headers = self._headers
        if body is not None:
            data = json.dumps(body).encode("utf-8")
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError,
                OSError, ValueError) as e:
            raise StorageError(f"Upstash 请求失败: {e}")
        if isinstance(payload, dict) and payload.get("error"):
            raise StorageError(f"Upstash 错误: {payload['error']}")
        return payload.get("result") if isinstance(payload, dict) else payload

    def get(self, key: str):
        raw = self._request("GET", f"get/{urllib.parse.quote(self._key(key), safe='')}")
        if raw is None:
            return None
        if key in _RAW_TEXT_KEYS:
            return raw
        return _json_loads(raw)

    def set(self, key: str, value) -> bool:
        raw = value if key in _RAW_TEXT_KEYS else _json_dumps(value)
        result = self._request(
            "POST", f"set/{urllib.parse.quote(self._key(key), safe='')}",
            {"value": raw},
        )
        return result == "OK" or result == 1 or result is not None

    def delete(self, key: str) -> bool:
        result = self._request("DELETE", f"del/{urllib.parse.quote(self._key(key), safe='')}")
        return result == 1

    def list_keys(self, prefix: str) -> list:
        # Redis KEYS 的 glob 元字符必须转义，否则前缀里的 _ / * 会跨命名空间匹配
        escaped = "".join("\\" + c if c in "\\*?[]" else c for c in self._key(prefix))
        pattern = urllib.parse.quote(escaped + "*", safe="*")
        result = self._request("GET", f"keys/{pattern}")
        if not isinstance(result, list):
            return []
        full = self.KEY_PREFIX
        return [key[len(full):] for key in result if key.startswith(full)]

    # ---------- 笔记：note:<user>:<id> → {"content", "mtime"} ----------
    def read_note(self, username: str, note_id: str) -> str | None:
        val = self.get(_note_key(username, note_id))
        if isinstance(val, dict):
            content = val.get("content")
            return content if isinstance(content, str) else None
        return None

    def write_note(self, username: str, note_id: str, content: str) -> bool:
        key = _note_key(username, note_id)
        if content == "":
            return self.delete(key)
        return self.set(key, {"content": content, "mtime": time.time()})

    def note_mtime(self, username: str, note_id: str) -> float | None:
        val = self.get(_note_key(username, note_id))
        if isinstance(val, dict):
            mtime = val.get("mtime")
            return mtime if isinstance(mtime, (int, float)) else None
        return None

    def note_size(self, username: str, note_id: str) -> int | None:
        # STRLEN 命令：返回值的字节长度（含 JSON 编码开销，展示用足够）
        try:
            result = self._request(
                "GET", f"strlen/{urllib.parse.quote(self._key(_note_key(username, note_id)), safe='')}"
            )
            return result if isinstance(result, int) else None
        except StorageError:
            return None

    def list_notes(self, username: str) -> list:
        prefix = f"{NOTE_KEY_PREFIX}{username}:"
        return [key[len(prefix):] for key in self.list_keys(prefix)]

    def iter_all_notes(self):
        for key in self.list_keys(NOTE_KEY_PREFIX):
            parsed = parse_note_key(key)
            if parsed:
                yield parsed

    # ---------- 锁：SET NX EX（跨实例互斥，带自动过期防死锁） ----------
    @contextmanager
    def lock(self, name: str):
        key = f"lock:{name}"
        token = secrets.token_hex(16)
        deadline = time.time() + self._LOCK_WAIT
        while True:
            try:
                acquired = self._request(
                    "POST", f"setnx/{urllib.parse.quote(self._key(key), safe='')}",
                    {"value": token, "ex": self._LOCK_TTL},
                )
            except StorageError:
                acquired = None
            if acquired == 1:
                break
            if time.time() >= deadline:
                raise StorageError(f"获取存储锁超时: {name}")
            time.sleep(0.1)
        try:
            yield
        finally:
            try:
                # 只释放自己的锁：持锁超过 TTL 后锁可能已被他人重新获取，
                # 无条件 DEL 会误删新持有者的锁
                current = self._request(
                    "GET", f"get/{urllib.parse.quote(self._key(key), safe='')}")
                if current == token:
                    self._request(
                        "DELETE", f"del/{urllib.parse.quote(self._key(key), safe='')}")
            except StorageError:
                pass


# ==================== postgres 后端（DATABASE_URL；storage_kv + storage_notes 等表，advisory lock 互斥） ====================
_SCHEMA_KV = """
CREATE TABLE IF NOT EXISTS storage_kv (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
)
"""
_SCHEMA_NOTES = """
CREATE TABLE IF NOT EXISTS storage_notes (
    username TEXT NOT NULL,
    note_id  TEXT NOT NULL,
    content  TEXT NOT NULL,
    mtime    DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (username, note_id)
)
"""
_SCHEMA_IMAGES = """
CREATE TABLE IF NOT EXISTS storage_images (
    username TEXT NOT NULL,
    image_id TEXT NOT NULL,
    data     BYTEA NOT NULL,
    mtime    DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (username, image_id)
)
"""

_SCHEMA_ATTACHMENTS = """
CREATE TABLE IF NOT EXISTS storage_attachments (
    username      TEXT NOT NULL,
    attachment_id TEXT NOT NULL,
    data          BYTEA NOT NULL,
    filename      TEXT NOT NULL DEFAULT '',
    content_type  TEXT NOT NULL DEFAULT 'application/octet-stream',
    mtime         DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (username, attachment_id)
)
"""


class PostgresBackend(StorageBackend):
    kind = "postgres"
    persistent = True
    _LOCK_WAIT = 15  # 获取锁最长等待秒数

    def __init__(self, database_url: str):
        if not database_url:
            raise StorageError("Postgres 后端需要 DATABASE_URL")
        self._dsn = database_url
        self._schema_ready = False
        self._schema_guard = threading.Lock()

    def _connect(self):
        if psycopg is None:
            raise StorageError("需要安装 psycopg 才能使用 postgres 后端：pip install 'psycopg[binary]'")
        try:
            return psycopg.connect(self._dsn, connect_timeout=10)
        except Exception as e:
            raise StorageError(f"Postgres 连接失败: {e}")

    def _ensure_schema(self):
        if self._schema_ready:
            return
        with self._schema_guard:
            if self._schema_ready:
                return
            conn = self._connect()
            try:
                with conn.cursor() as cur:
                    cur.execute(_SCHEMA_KV)
                    cur.execute(_SCHEMA_NOTES)
                    cur.execute(_SCHEMA_IMAGES)
                    cur.execute(_SCHEMA_ATTACHMENTS)
                conn.commit()
                self._schema_ready = True
            except StorageError:
                raise
            except Exception as e:
                raise StorageError(f"Postgres 初始化表失败: {e}")
            finally:
                conn.close()

    def _execute(self, sql: str, params=(), fetch: str | None = None):
        """执行 SQL。fetch="one" 取单行首列、fetch="all" 取全部行，否则返回受影响行数。"""
        self._ensure_schema()
        conn = self._connect()
        try:
            with conn.cursor() as cur:
                cur.execute(sql, params)
                if fetch == "one":
                    row = cur.fetchone()
                    return row[0] if row is not None else None
                if fetch == "all":
                    return cur.fetchall()
                affected = cur.rowcount
            conn.commit()
            return affected
        except StorageError:
            raise
        except Exception as e:
            raise StorageError(f"Postgres 操作失败: {e}")
        finally:
            conn.close()

    def get(self, key: str):
        raw = self._execute(
            "SELECT value FROM storage_kv WHERE key = %s", (key,), fetch="one")
        if raw is None:
            return None
        if key in _RAW_TEXT_KEYS:
            return raw
        return _json_loads(raw)

    def set(self, key: str, value) -> bool:
        raw = value if key in _RAW_TEXT_KEYS else _json_dumps(value)
        self._execute(
            "INSERT INTO storage_kv (key, value) VALUES (%s, %s) "
            "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
            (key, raw),
        )
        return True

    def delete(self, key: str) -> bool:
        return bool(self._execute("DELETE FROM storage_kv WHERE key = %s", (key,)))

    def list_keys(self, prefix: str) -> list:
        # LIKE 的 % / _ 必须转义，否则前缀含通配符时会枚举/误删其它命名空间
        escaped = (prefix.replace("\\", "\\\\")
                   .replace("%", "\\%").replace("_", "\\_"))
        rows = self._execute(
            "SELECT key FROM storage_kv WHERE key LIKE %s ESCAPE '\\'",
            (escaped + "%",), fetch="all")
        return [r[0] for r in rows]

    # ---------- 笔记：storage_notes 表 ----------
    def read_note(self, username: str, note_id: str) -> str | None:
        return self._execute(
            "SELECT content FROM storage_notes WHERE username = %s AND note_id = %s",
            (username, note_id), fetch="one")

    def write_note(self, username: str, note_id: str, content: str) -> bool:
        if content == "":
            self._execute(
                "DELETE FROM storage_notes WHERE username = %s AND note_id = %s",
                (username, note_id))
            return True
        self._execute(
            "INSERT INTO storage_notes (username, note_id, content, mtime) "
            "VALUES (%s, %s, %s, %s) "
            "ON CONFLICT (username, note_id) DO UPDATE SET "
            "content = EXCLUDED.content, mtime = EXCLUDED.mtime",
            (username, note_id, content, time.time()),
        )
        return True

    def note_mtime(self, username: str, note_id: str) -> float | None:
        return self._execute(
            "SELECT mtime FROM storage_notes WHERE username = %s AND note_id = %s",
            (username, note_id), fetch="one")

    def note_size(self, username: str, note_id: str) -> int | None:
        return self._execute(
            "SELECT octet_length(content) FROM storage_notes WHERE username = %s AND note_id = %s",
            (username, note_id), fetch="one")

    def list_notes(self, username: str) -> list:
        rows = self._execute(
            "SELECT note_id FROM storage_notes WHERE username = %s", (username,), fetch="all")
        return [r[0] for r in rows]

    def iter_all_notes(self):
        rows = self._execute(
            "SELECT username, note_id FROM storage_notes", fetch="all")
        for username, note_id in rows:
            yield username, note_id

    # ---------- 图片：storage_images 表（BYTEA 原生二进制） ----------
    def write_image(self, username: str, image_id: str, data: bytes) -> bool:
        self._execute(
            "INSERT INTO storage_images (username, image_id, data, mtime) "
            "VALUES (%s, %s, %s, %s) "
            "ON CONFLICT (username, image_id) DO UPDATE "
            "SET data = EXCLUDED.data, mtime = EXCLUDED.mtime",
            (username, image_id, psycopg.Binary(bytes(data)), time.time()))
        return True

    def read_image(self, username: str, image_id: str) -> bytes | None:
        value = self._execute(
            "SELECT data FROM storage_images WHERE username = %s AND image_id = %s",
            (username, image_id), fetch="one")
        return bytes(value) if value is not None else None

    def delete_image(self, username: str, image_id: str) -> bool:
        return bool(self._execute(
            "DELETE FROM storage_images WHERE username = %s AND image_id = %s",
            (username, image_id)))

    def image_mtime(self, username: str, image_id: str) -> float | None:
        return self._execute(
            "SELECT mtime FROM storage_images WHERE username = %s AND image_id = %s",
            (username, image_id), fetch="one")

    def image_size(self, username: str, image_id: str) -> int | None:
        return self._execute(
            "SELECT octet_length(data) FROM storage_images WHERE username = %s AND image_id = %s",
            (username, image_id), fetch="one")

    def list_images(self, username: str) -> list:
        rows = self._execute(
            "SELECT image_id FROM storage_images WHERE username = %s", (username,), fetch="all")
        return [r[0] for r in rows]

    def image_usage(self, username: str) -> int:
        total = self._execute(
            "SELECT COALESCE(SUM(octet_length(data)), 0) FROM storage_images WHERE username = %s",
            (username,), fetch="one")
        return int(total or 0)

    # ---------- 附件：storage_attachments 表 ----------
    def write_attachment(self, username: str, attachment_id: str, data: bytes,
                         filename: str = "", content_type: str = "application/octet-stream") -> bool:
        self._execute(
            "INSERT INTO storage_attachments (username, attachment_id, data, filename, content_type, mtime) "
            "VALUES (%s, %s, %s, %s, %s, %s) "
            "ON CONFLICT (username, attachment_id) DO UPDATE "
            "SET data = EXCLUDED.data, filename = EXCLUDED.filename, "
            "content_type = EXCLUDED.content_type, mtime = EXCLUDED.mtime",
            (username, attachment_id, psycopg.Binary(bytes(data)), filename, content_type, time.time()))
        return True

    def read_attachment(self, username: str, attachment_id: str) -> bytes | None:
        value = self._execute(
            "SELECT data FROM storage_attachments WHERE username = %s AND attachment_id = %s",
            (username, attachment_id), fetch="one")
        return bytes(value) if value is not None else None

    def read_attachment_meta(self, username: str, attachment_id: str) -> dict | None:
        row = self._execute(
            "SELECT filename, content_type, mtime, octet_length(data) "
            "FROM storage_attachments WHERE username = %s AND attachment_id = %s",
            (username, attachment_id), fetch="one")
        if row is None:
            return None
        return {
            "filename": row[0] or attachment_id,
            "content_type": row[1] or "application/octet-stream",
            "mtime": row[2],
            "size": row[3],
        }

    def delete_attachment(self, username: str, attachment_id: str) -> bool:
        return bool(self._execute(
            "DELETE FROM storage_attachments WHERE username = %s AND attachment_id = %s",
            (username, attachment_id)))

    def attachment_mtime(self, username: str, attachment_id: str) -> float | None:
        return self._execute(
            "SELECT mtime FROM storage_attachments WHERE username = %s AND attachment_id = %s",
            (username, attachment_id), fetch="one")

    def attachment_size(self, username: str, attachment_id: str) -> int | None:
        return self._execute(
            "SELECT octet_length(data) FROM storage_attachments WHERE username = %s AND attachment_id = %s",
            (username, attachment_id), fetch="one")

    def list_attachments(self, username: str) -> list:
        rows = self._execute(
            "SELECT attachment_id FROM storage_attachments WHERE username = %s",
            (username,), fetch="all")
        return [r[0] for r in rows]

    def attachment_usage(self, username: str) -> int:
        total = self._execute(
            "SELECT COALESCE(SUM(octet_length(data)), 0) FROM storage_attachments WHERE username = %s",
            (username,), fetch="one")
        return int(total or 0)

    # ---------- 锁：PG advisory lock（跨实例互斥，事务结束自动释放） ----------
    @contextmanager
    def lock(self, name: str):
        self._ensure_schema()
        conn = self._connect()
        deadline = time.time() + self._LOCK_WAIT
        try:
            while True:
                try:
                    with conn.cursor() as cur:
                        cur.execute("SELECT pg_try_advisory_xact_lock(hashtextextended(%s, 0))", (name,))
                        acquired = cur.fetchone()[0]
                except StorageError:
                    raise
                except Exception as e:
                    raise StorageError(f"Postgres 锁失败: {e}")
                if acquired:
                    break
                if time.time() >= deadline:
                    raise StorageError(f"获取存储锁超时: {name}")
                time.sleep(0.1)
            try:
                yield
            finally:
                try:
                    conn.rollback()  # 释放 advisory xact lock
                except Exception:
                    pass
        finally:
            conn.close()


# ==================== 后端选择 ====================
def select_backend() -> StorageBackend:
    mode = os.environ.get("RUSIN_STORAGE", "").strip().lower()
    kv_url = os.environ.get("KV_REST_API_URL", "").strip()
    kv_token = os.environ.get("KV_REST_API_TOKEN", "").strip()
    database_url = os.environ.get("DATABASE_URL", "").strip()

    if mode == "postgres":
        return PostgresBackend(database_url)
    if mode == "upstash":
        return UpstashBackend(kv_url, kv_token)
    if mode == "memory":
        return MemoryBackend()
    if mode == "file":
        return FileBackend()
    if mode == "sqlite":
        return _sqlite_backend()
    # 自动识别：KV 环境变量 → upstash；DATABASE_URL → postgres；无服务器 → memory；默认 sqlite
    if kv_url and kv_token:
        return UpstashBackend(kv_url, kv_token)
    if database_url:
        return PostgresBackend(database_url)
    if SERVERLESS:
        return MemoryBackend()
    return _sqlite_backend()


def _sqlite_backend() -> StorageBackend:
    """构造本地默认后端，并在首次启用时迁移旧版根目录运行数据。"""
    from app.core.storage_sqlite import SqliteBackend, migrate_legacy_data_root
    migrate_legacy_data_root()
    return SqliteBackend()


storage = select_backend()