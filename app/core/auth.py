"""密码哈希、会话管理、密码复杂度检查与会话清理"""
import re
import time
import hashlib
import hmac
import secrets

from app.core import config
from app.core.store import (
    delete_sessions_if,
    reload_sessions,
    remove_session,
    sessions,
    sessions_lock,
    store_session,
)
from app.core.logger import create_logger

# PBKDF2-HMAC-SHA256 慢哈希（≥10 万迭代）；仅接受该格式，旧版非 PBKDF2 哈希
# 不再校验（如历史数据确有旧哈希，需重置密码）
PBKDF2_ITERATIONS = 100000
PBKDF2_PREFIX = "pbkdf2_sha256"


logger = create_logger("auth")

# ---------- 密码哈希 ----------
def generate_salt():
    return secrets.token_hex(16)


def hash_password(password: str, salt: str) -> str:
    """生成 PBKDF2 格式哈希：pbkdf2_sha256$<迭代次数>$<十六进制摘要>"""
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), bytes.fromhex(salt), PBKDF2_ITERATIONS
    ).hex()
    return f"{PBKDF2_PREFIX}${PBKDF2_ITERATIONS}${digest}"


def verify_password(password: str, salt: str, hashed: str) -> bool:
    """常量时间比较。仅支持 PBKDF2-SHA256 格式哈希。"""
    try:
        if isinstance(hashed, str) and hashed.startswith(PBKDF2_PREFIX + "$"):
            try:
                _, iterations_str, digest = hashed.split("$")
                iterations = int(iterations_str)
                computed = hashlib.pbkdf2_hmac(
                    "sha256", password.encode("utf-8"), bytes.fromhex(salt), iterations
                ).hex()
                return hmac.compare_digest(computed, digest)
            except (ValueError, TypeError):
                return False
    except Exception:
        return False
    return False


# ---------- 会话管理 ----------
def generate_session_token():
    return secrets.token_hex(32)


def hash_token(token: str) -> str:
    """对token进行SHA-256哈希"""
    return hashlib.sha256(token.encode()).hexdigest()


def create_session(username: str) -> str:
    """创建会话，返回原始token，存储时使用哈希作为键（跨进程安全落盘）"""
    token = generate_session_token()
    token_hash = hash_token(token)
    store_session(token_hash, {
        "username": username,
        "created_at": time.time()
    })
    return token


def delete_session(token: str):
    remove_session(hash_token(token))


# ---------- 会话 Cookie ----------
# auth/twofa/oauth/email 共用，保证 HttpOnly/SameSite/Secure 属性一致
# 非 HttpOnly 的轻量提示：仅表示"可能已登录"，让 SPA 首屏提前知道要不要等会话
# 接口（前端只把它当性能提示，真正的权限判断仍以服务端会话为准）。
AUTH_HINT_COOKIE = "rusin_auth_hint"


def session_cookie_max_age() -> int:
    """登录 Cookie 的有效期（秒）：开了会话超时按超时算，否则用默认值。"""
    if config.SESSION_TIMEOUT_ENABLED:
        return int(config.SESSION_TIMEOUT_SECONDS)
    return config.COOKIE_MAX_AGE_DEFAULT


def set_session_cookie(resp, token: str):
    """为响应写入登录会话 Cookie（HttpOnly + SameSite=Lax）。"""
    max_age = session_cookie_max_age()
    resp.set_cookie(config.SESSION_COOKIE, value=token, max_age=max_age,
                    httponly=True, samesite="Lax",
                    secure=config.SECURE_COOKIES, path="/")
    resp.set_cookie(AUTH_HINT_COOKIE, value="1", max_age=max_age,
                    httponly=False, samesite="Lax",
                    secure=config.SECURE_COOKIES, path="/")
    return resp


def clear_session_cookie(resp):
    """清除登录会话 Cookie。"""
    resp.delete_cookie(config.SESSION_COOKIE, path="/")
    resp.delete_cookie(AUTH_HINT_COOKIE, path="/")
    return resp


# 多进程部署下内存 sessions 可能与磁盘不一致，读取前周期性重载
_SESSIONS_RESYNC_INTERVAL = 2.0
_last_sessions_resync = 0.0


def get_session_user(token: str) -> str | None:
    """验证token，返回用户名，若超时或不存在则返回None"""
    global _last_sessions_resync
    now = time.time()
    if now - _last_sessions_resync >= _SESSIONS_RESYNC_INTERVAL:
        _last_sessions_resync = now
        reload_sessions()

    token_hash = hash_token(token)
    expired = False
    with sessions_lock:
        session = sessions.get(token_hash)
        if not session or not isinstance(session, dict):
            return None
        username = session.get("username")
        if not username:
            return None
        # 检查超时
        created_at = session.get("created_at")
        if config.SESSION_TIMEOUT_ENABLED and isinstance(created_at, (int, float)):
            if time.time() - created_at > config.SESSION_TIMEOUT_SECONDS:
                expired = True
    if expired:
        remove_session(token_hash)
        return None
    return username


# ---------- 过期会话清理（BUG-013） ----------
def purge_expired_sessions() -> int:
    """删除已过期的会话，返回删除数量（仅在启用会话超时时生效）"""
    if not config.SESSION_TIMEOUT_ENABLED:
        return 0
    now = time.time()
    cutoff = now - config.SESSION_TIMEOUT_SECONDS

    def _is_expired(_hash, sess):
        if not isinstance(sess, dict):
            return False  # 损坏/旧版数据，跳过（BUG-7）
        created_at = sess.get("created_at")
        if not isinstance(created_at, (int, float)):
            return False
        return created_at < cutoff

    removed = delete_sessions_if(_is_expired)
    if removed:
        logger.info(f"[清除] 已清除 {removed} 个过期会话")
    return removed


def session_cleanup_loop():
    """后台线程：定时清除过期会话"""
    while True:
        time.sleep(config.SESSION_CLEANUP_INTERVAL)
        try:
            purge_expired_sessions()
        except Exception as e:
            logger.error(f"[错误] 会话清理失败: {e}")


# ---------- 密码复杂度检查（根据配置） ----------
def check_password_complexity(password: str) -> bool:
    if len(password) < config.PW_MIN_LENGTH:
        return False
    # BUG-108: 超长密码直接拒绝，避免超长输入进入 PBKDF2 慢哈希消耗 CPU
    if len(password) > config.PW_MAX_LENGTH:
        return False
    if config.PW_REQUIRE_UPPER and not re.search(r'[A-Z]', password):
        return False
    if config.PW_REQUIRE_LOWER and not re.search(r'[a-z]', password):
        return False
    if config.PW_REQUIRE_DIGIT and not re.search(r'[0-9]', password):
        return False
    if config.PW_REQUIRE_SPECIAL:
        # 特殊字符：排除 / \ ( ) " '
        excluded = r'\/\(\)"\''
        special_pattern = r'[^A-Za-z0-9' + re.escape(excluded) + r']'
        if not re.search(special_pattern, password):
            return False
    return True
