"""Flask app factory：组装所有扩展、蓝图、请求钩子（from app import create_app）"""
import logging
import os
import secrets
import threading

from flask import Flask, render_template

from app.core import config
from app.core.background import start_background_threads
from app.core.extensions import csrf, limiter, cache
from app.core.i18n import register_i18n
from app.core.ip_utils import log_ip_policy
from app.core.middleware import register_request_hooks
from app.core.storage import StorageError, storage
from app.apps.registry import register_blueprints

logger = logging.getLogger("rusin-note")


_secret_key_lock = threading.Lock()


def _load_or_create_secret_key() -> str:
    """获取 SECRET_KEY：多实例/多次重启共用同一密钥（否则 CSRF 签名跨实例随机失效）。

    优先级：环境变量 RUSIN_SECRET_KEY > 存储后端 secret_key（file 后端即
    旧的 .secret_key 文件，upstash 后端存于外部 KV，多实例共享）> 随机兜底。

    首次生成须在存储锁内重读后写入：多 worker 同时冷启动时，否则每个 worker
    都会生成自己的密钥并认为写入成功，导致 CSRF/会话签名互不认。
    """
    key = os.environ.get("RUSIN_SECRET_KEY", "").strip()
    if key:
        return key
    if storage.persistent:
        with _secret_key_lock:
            try:
                with storage.lock("secret_key"):
                    key = storage.get("secret_key")
                    if isinstance(key, str) and key.strip():
                        return key.strip()
                    new_key = secrets.token_hex(32)
                    if storage.set("secret_key", new_key):
                        return new_key
            except StorageError:
                pass
    # 兜底：无法持久化时退回随机密钥（仅影响重启/多实例一致性）
    return secrets.token_hex(32)


def _redis_available(url: str) -> bool:
    """探测 Redis 是否可连通。

    Flask-Caching 的 RedisCache.init_app 不会真正建连，连接失败要等到首个
    请求才暴露（导致请求内反复刷错误日志）。这里主动 ping 一次，不可达时
    让缓存降级到 SimpleCache。
    """
    try:
        import redis
        client = redis.from_url(
            url, socket_connect_timeout=2, socket_timeout=2, retry_on_timeout=False)
        try:
            return bool(client.ping())
        finally:
            try:
                client.close()
            except Exception:
                pass
    except Exception:
        return False


def _init_cache_backend(app: Flask) -> None:
    """根据 config.json 的 cache.backend 配置初始化缓存后端，自动降级到 SimpleCache"""
    if not config.CACHE_ENABLED:
        cache.init_app(app, config={"CACHE_TYPE": "null"})
        return
    backend = config.CACHE_BACKEND
    if backend == "redis":
        if _redis_available(config.CACHE_REDIS_URL):
            cache.init_app(app, config={
                "CACHE_TYPE": "RedisCache",
                "CACHE_DEFAULT_TIMEOUT": config.CACHE_DEFAULT_TIMEOUT,
                "CACHE_REDIS_URL": config.CACHE_REDIS_URL,
            })
            return
        logger.warning(
            "Redis 缓存不可达（%s），已降级到 SimpleCache", config.CACHE_REDIS_URL)
    cache.init_app(app, config={
        "CACHE_TYPE": "SimpleCache",
        "CACHE_DEFAULT_TIMEOUT": config.CACHE_DEFAULT_TIMEOUT,
    })


def create_app() -> Flask:
    app = Flask(
        __name__,
        template_folder=os.path.join(os.path.dirname(os.path.dirname(__file__)), "templates"),
        static_folder="static",
        static_url_path="/static",
    )

    # 注册 Jinja filter：format_note_time（将 Unix 时间戳格式化为可读时间）
    from app.core.utils import format_note_time
    app.jinja_env.filters["format_note_time"] = format_note_time

    secret = os.environ.get("RUSIN_SECRET_KEY")
    if not secret:
        secret = _load_or_create_secret_key()

    app.config.update(
        SECRET_KEY=secret,
        # 模板改动即时生效：避免服务进程持有旧模板（曾因改模板后未重启看到旧页面）
        TEMPLATES_AUTO_RELOAD=True,
        # 全局请求体上限：笔记保存、图片上传与附件上传共用，取三者较大值；
        # 表单字段内存上限与之对齐，否则 Flask 默认 500KB 会先于应用配置拒绝大笔记
        MAX_CONTENT_LENGTH=max(config.MAX_CONTENT_BYTES, config.MAX_IMAGE_SIZE_BYTES, config.MAX_ATTACHMENT_SIZE_BYTES),
        MAX_FORM_MEMORY_SIZE=max(config.MAX_CONTENT_BYTES, config.MAX_IMAGE_SIZE_BYTES, config.MAX_ATTACHMENT_SIZE_BYTES),
        SESSION_COOKIE_SECURE=config.SECURE_COOKIES,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        WTF_CSRF_TIME_LIMIT=None,
        RATELIMIT_STORAGE_URI=os.environ.get("REDIS_URL") or "memory://",
        GLOBAL_CDN=config.GLOBAL_CDN,
        DEBUG_PANEL=config.DEBUG_PANEL,
    )
    # 仅当白名单非空时启用 Flask Host 校验（空列表会拒绝所有 Host）
    if config.TRUSTED_HOSTS:
        app.config["TRUSTED_HOSTS"] = list(config.TRUSTED_HOSTS)
    if config.PREFERRED_URL_SCHEME:
        app.config["PREFERRED_URL_SCHEME"] = config.PREFERRED_URL_SCHEME

    if config.DEBUG_PANEL:
        logger.warning("调试面板已开启（RUSIN_DEBUG_PANEL）：页面将暴露验证码与风控敏感信息，仅限本地排障")

    log_ip_policy()

    # 不用 ProxyFix（伪造 XFF 可改写 remote_addr，架空可信代理校验）；
    # 客户端 IP 统一由 middleware + ip_utils 在 trusted_proxies 内安全解析
    csrf.init_app(app)
    # 钩子须先于 limiter 注册：应用级限流在 before_request 读 g.client_ip/exempt
    register_request_hooks(app)
    limiter.init_app(app)
    _init_cache_backend(app)
    register_i18n(app)
    register_blueprints(app)
    register_error_handlers(app)

    @app.after_request
    def _security_headers(resp):
        # 全站基础安全头：禁止 MIME 嗅探、防点击劫持、限制 Referer 泄露。
        # CSP 未启用：模板大量内联脚本/样式，需单独梳理 nonce 后再上。
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        return resp

    if not app.config.get("TESTING") and not config.SERVERLESS:
        start_background_threads()
        # 插件 Phase 2：定期检查上游更新（Phase 1 安装在 register_blueprints 内完成）
        from app.core import plugins
        plugins.start_update_thread(app)

    return app


def register_error_handlers(app: Flask) -> None:
    """v2.0 错误处理：``/api/`` 一律 JSON，其余沿用旧版 HTML 错误页。

    单页应用通过 fetch 调用接口，若返回 HTML 错误页会导致前端解析失败并给出
    误导性提示；因此这里按前缀分流，接口侧始终返回统一信封。
    """
    from flask import g, jsonify, make_response, request

    from flask_wtf.csrf import CSRFError
    from app.core.i18n import t

    def _is_api() -> bool:
        return request.path.startswith("/api/")

    def _api_error(status: int, message: str = "", code: str = ""):
        lang = getattr(g, "lang", "zh")
        if not message:
            message = t(lang, "err_too_many_requests") if status == 429 else "请求失败"
        resp = jsonify({"ok": False, "error": message,
                        "code": code or f"http_{status}"})
        if status == 429:
            resp.headers["Retry-After"] = "1"
        return resp, status

    @app.errorhandler(CSRFError)
    def err_csrf(e):
        if _is_api():
            lang = getattr(g, "lang", "zh")
            return _api_error(400, t(lang, "err_csrf"), "csrf")
        if request.path.startswith("/user/") and request.method == "POST":
            lang = getattr(g, "lang", "zh")
            return jsonify({"error": t(lang, "err_csrf")}), 400
        return render_template("errors/400.html",
                               message=str(getattr(e, "description", "Bad Request"))), 400

    @app.errorhandler(400)
    def err_400(e):
        if _is_api():
            return _api_error(400, str(getattr(e, "description", "") or ""), "bad_request")
        return render_template("errors/400.html",
                               message=str(getattr(e, "description", "Bad Request"))), 400

    @app.errorhandler(401)
    def err_401(e):
        if _is_api():
            lang = getattr(g, "lang", "zh")
            return _api_error(401, t(lang, "err_login_required"), "unauthorized")
        shares = bool(request.path.startswith("/user/") and "/shares" in request.path)
        return render_template("errors/401.html", shares=shares,
                               message=str(getattr(e, "description", "") or "")), 401

    @app.errorhandler(403)
    def err_403(e):
        if _is_api():
            return _api_error(403, str(getattr(e, "description", "") or ""), "forbidden")
        return render_template("errors/400.html",
                               message=str(getattr(e, "description", "Forbidden"))), 403

    @app.errorhandler(404)
    def err_404(e):
        if _is_api():
            return _api_error(404, "Not Found", "not_found")
        return render_template("errors/404.html"), 404

    @app.errorhandler(413)
    def err_413(e):
        if _is_api():
            lang = getattr(g, "lang", "zh")
            from app.core import config as app_config
            return _api_error(413, t(lang, "err_file_too_large",
                                     max=app_config.MAX_ATTACHMENT_SIZE_KB), "too_large")
        if request.path.startswith("/user/") and request.method == "POST":
            lang = getattr(g, "lang", "zh")
            from app.core import config as app_config
            return jsonify({"error": t(lang, "err_file_too_large",
                                       max=app_config.MAX_ATTACHMENT_SIZE_KB)}), 413
        return render_template("errors/400.html", message="Request body too large"), 413

    @app.errorhandler(429)
    def err_429(e):
        """429 响应：接口与附件上传返回 JSON（前端需展示具体原因），其余返回错误页。"""
        lang = getattr(g, "lang", "zh")
        if _is_api() or (request.method == "POST" and request.path.startswith("/user/")
                         and request.path.endswith("/attachments")):
            return _api_error(429, t(lang, "err_too_many_requests"), "rate_limited")
        message = str(getattr(e, "description", "") or "")
        resp = make_response(render_template("errors/429.html", message=message), 429)
        resp.headers["Retry-After"] = "1"
        return resp

    @app.errorhandler(500)
    def err_500(e):
        # 接口错误也落一份带堆栈的日志：data/log 的专用 logger 此前完全没有记录
        logger.exception("未处理异常: %s %s", request.method, request.path)
        if _is_api():
            return _api_error(500, "服务器内部错误", "server_error")
        return render_template("errors/500.html"), 500
