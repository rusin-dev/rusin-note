"""Cap 人机验证端到端测试（pytest + logging）。

覆盖：
- 登录：缺 token / 假 token / 过期 token / 服务不可达 一律拒绝，真实 token 放行；
- 一次性：同一个 token 第二次校验必然失败（服务端语义由假 siteverify 复刻）；
- 注册：缺 token 不建号，带 token 成功；服务条款仍先于验证码判定；
- 第三方登录发起：GET 永远拿不到 token 故被拒，POST 带 token 才跳授权页；
- 开关关闭时行为回到「无需验证」。

``siteverify`` 用假的 HTTP 层（``app.core.cap._open``）复刻 Cap 服务端语义：
token 存在且未用过 → ``{"success": true}``；用过/不存在 → 404 ``Token not found``；
过期 → 403 ``Token expired``。这样测试不依赖外网，也验证了「只认 success」的判定。

运行：``pytest tests/test_cap_captcha.py``
"""
from __future__ import annotations

import io
import json
import logging
import urllib.error

import pytest

from app.core import cap as cap_mod
from app.core import config
from app.core.auth import generate_salt, hash_password
from app.core.feature_flags import FEATURE_KEYS, set_flags
from app.core.extensions import cache
from app.core.extensions import cache
from app.core.store import get_user, register_user
from support import CAP_STATE, DEFAULT_PASSWORD, csrf_of, expect, login, logout

logger = logging.getLogger("rusin.tests.cap")

USER = "capuser"
SECRET = "sk-test-secret"
# conftest 的 autouse fixture 会把 cap.required 换成开关版本；这里保存真实实现备用
REAL_REQUIRED = cap_mod.required


class FakeResponse:
    """urllib 上下文管理器的最小子集。"""

    def __init__(self, payload: dict):
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self, size: int = -1) -> bytes:
        return self._raw if size < 0 else self._raw[:size]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeCapServer:
    """假的 Cap 服务端：签发/校验一次性 token，可切换成宕机或过期。"""

    def __init__(self, secret: str = SECRET):
        self.secret = secret
        self.tokens: set[str] = set()
        self.calls: list[dict] = []
        self.mode = "ok"  # ok | down | expired

    def issue(self, token: str = "cap-token-1") -> str:
        self.tokens.add(token)
        return token

    def _error(self, request, status: int, phrase: str, message: str):
        return urllib.error.HTTPError(
            request.full_url, status, phrase, {},
            io.BytesIO(json.dumps({"success": False, "error": message}).encode("utf-8")))

    def __call__(self, request, timeout=None):
        body = json.loads((request.data or b"{}").decode("utf-8"))
        self.calls.append({
            "url": getattr(request, "full_url", ""),
            "body": body,
            "timeout": timeout,
        })
        if self.mode == "down":
            raise urllib.error.URLError("Connection refused")
        if self.mode == "expired":
            raise self._error(request, 403, "Forbidden", "Token expired")
        if body.get("secret") != self.secret:
            raise self._error(request, 403, "Forbidden", "Invalid site key or secret")
        token = body.get("response")
        if token not in self.tokens:
            raise self._error(request, 404, "Not Found", "Token not found")
        self.tokens.discard(token)  # 一次性：重放必然失败
        return FakeResponse({"success": True})


@pytest.fixture(autouse=True)
def _enable_cap(monkeypatch):
    """打开验证，并把 siteverify 换成假服务端（真实 verify 逻辑照跑）。"""
    CAP_STATE["on"] = True
    monkeypatch.setattr(cap_mod, "required", REAL_REQUIRED)
    monkeypatch.setattr(config, "CAP_URL", "https://cap.test")
    monkeypatch.setattr(config, "CAP_SITE_KEY", "abcdef1234")
    monkeypatch.setattr(config, "CAP_SECRET", SECRET)
    monkeypatch.setattr(config, "CAP_TIMEOUT", 3.0)
    server = FakeCapServer()
    monkeypatch.setattr(cap_mod, "_open", server)
    set_flags({key: True for key in FEATURE_KEYS})
    cache.clear()
    yield server
    CAP_STATE["on"] = False


def _create_user(username: str) -> None:
    """绕过 HTTP 直接建号：这些用例只关心登录/注册的路由判定。"""
    if get_user(username):
        return
    salt = generate_salt()
    register_user(username, {"salt": salt, "hash": hash_password(DEFAULT_PASSWORD, salt)})


def _login_post(client, username, password, token=None):
    html = client.get("/login").get_data(as_text=True)
    data = {"username": username, "password": password, "csrf_token": csrf_of(html)}
    if token is not None:
        data["cap-token"] = token
    return client.post("/login", data=data)


def _register_post(client, username, token=None):
    html = client.get("/register").get_data(as_text=True)
    data = {
        "username": username, "password": DEFAULT_PASSWORD, "confirm": DEFAULT_PASSWORD,
        "csrf_token": csrf_of(html), "agree_terms": "1",
    }
    if token is not None:
        data["cap-token"] = token
    return client.post("/register", data=data)


class TestCapLogin:
    def test_page_renders_widget(self, ctx):
        logger.info("=== [A] 登录页渲染 Cap widget 端点 ===")
        html = ctx.client.get("/login").get_data(as_text=True)
        expect("<cap-widget" in html, "登录页含 cap-widget 组件")
        expect('data-cap-api-endpoint="https://cap.test/abcdef1234/"' in html,
               "端点带站点公钥与结尾斜杠")
        expect("cap-widget-0.1" in html, "自托管 widget 脚本就位")
        expect("captcha_token" not in html, "旧验证码字段已彻底移除")

    def test_missing_token_rejected(self, ctx, _enable_cap):
        logger.info("=== [B] 未完成验证（无 token）拒绝登录 ===")
        _create_user(USER)
        resp = _login_post(ctx.client, USER, DEFAULT_PASSWORD)
        expect(resp.status_code == 400, "缺 token 返回 400")
        expect(ctx.client.get(f"/user/{USER}").status_code == 401, "会话未建立")
        expect(_enable_cap.calls == [], "缺 token 时不会去打 siteverify")

    def test_junk_token_rejected(self, ctx, _enable_cap):
        logger.info("=== [C] 假 token 拒绝登录 ===")
        resp = _login_post(ctx.client, USER, DEFAULT_PASSWORD, token="junk-token")
        expect(resp.status_code == 400, "假 token 返回 400")
        expect(ctx.client.get(f"/user/{USER}").status_code == 401, "会话未建立")

    def test_valid_token_logs_in(self, ctx, _enable_cap):
        logger.info("=== [D] 真实 token 登录成功 ===")
        token = _enable_cap.issue()
        resp = _login_post(ctx.client, USER, DEFAULT_PASSWORD, token=token)
        expect(resp.status_code in (200, 302), "带有效 token 登录成功")
        expect(ctx.client.get(f"/user/{USER}").status_code == 200, "会话已建立")
        call = _enable_cap.calls[-1]
        expect(call["url"] == "https://cap.test/abcdef1234/siteverify", "打到正确端点")
        expect(call["body"] == {"secret": SECRET, "response": token}, "只发 secret 与 response")
        expect(call["timeout"] == 3.0, "使用配置的超时")

    def test_token_single_use(self, ctx, _enable_cap):
        logger.info("=== [E] 同一 token 重放失效 ===")
        token = _enable_cap.issue("cap-replay")
        first = _login_post(ctx.client, USER, DEFAULT_PASSWORD, token=token)
        expect(first.status_code in (200, 302), "首次提交成功")
        logout(ctx.client)
        second = _login_post(ctx.client, USER, DEFAULT_PASSWORD, token=token)
        expect(second.status_code == 400, "同一 token 第二次被拒")
        expect(ctx.client.get(f"/user/{USER}").status_code == 401, "未被再次登录")

    def test_expired_token_rejected(self, ctx, _enable_cap):
        logger.info("=== [F] 过期 token 拒绝 ===")
        _enable_cap.mode = "expired"
        resp = _login_post(ctx.client, USER, DEFAULT_PASSWORD, token="cap-expired")
        expect(resp.status_code == 400, "过期 token 返回 400")
        expect(ctx.client.get(f"/user/{USER}").status_code == 401, "会话未建立")

    def test_cap_unreachable_rejected(self, ctx, _enable_cap):
        logger.info("=== [G] Cap 不可达时拒绝（fail closed）===")
        _enable_cap.mode = "down"
        resp = _login_post(ctx.client, USER, DEFAULT_PASSWORD, token="cap-whatever")
        expect(resp.status_code == 400, "网络错误返回 400")
        expect(ctx.client.get(f"/user/{USER}").status_code == 401, "会话未建立")

    def test_only_boolean_success_accepted(self, ctx, _enable_cap):
        logger.info("=== [H] 只认 success:true ===")
        ctx.app  # 确保应用上下文已建立（cap 直接调用不依赖请求）
        import app.core.cap as cap_mod_local
        original = cap_mod_local._open
        try:
            cap_mod_local._open = lambda *a, **kw: FakeResponse({"success": "true"})
            expect(not cap_mod_local.verify("cap-token-x"), 'success 为字符串 "true" 不算通过')
            cap_mod_local._open = lambda *a, **kw: FakeResponse({"success": False})
            expect(not cap_mod_local.verify("cap-token-x"), "success:false 拒绝")
            cap_mod_local._open = lambda *a, **kw: FakeResponse({})
            expect(not cap_mod_local.verify("cap-token-x"), "缺 success 字段拒绝")
        finally:
            cap_mod_local._open = original


class TestCapRegister:
    NEW_USER = "capreg"

    def test_missing_token_rejected(self, ctx, _enable_cap):
        logger.info("=== [I] 缺 token 拒绝注册 ===")
        html = ctx.client.get("/register").get_data(as_text=True)
        expect("<cap-widget" in html, "注册页同样渲染 widget")
        resp = _register_post(ctx.client, self.NEW_USER)
        expect(resp.status_code == 400, "缺 token 返回 400")
        expect(not (get_user(self.NEW_USER) or {}).get("salt"), "用户未被创建")

    def test_junk_token_rejected(self, ctx, _enable_cap):
        logger.info("=== [J] 假 token 拒绝注册 ===")
        resp = _register_post(ctx.client, self.NEW_USER, token="junk")
        expect(resp.status_code == 400, "假 token 返回 400")
        expect(not (get_user(self.NEW_USER) or {}).get("salt"), "用户未被创建")

    def test_valid_token_registers(self, ctx, _enable_cap):
        logger.info("=== [K] 带有效 token 注册成功 ===")
        resp = _register_post(ctx.client, self.NEW_USER, token=_enable_cap.issue("cap-register"))
        expect(resp.status_code == 302, "注册成功 -> 302")
        expect(bool((get_user(self.NEW_USER) or {}).get("salt")), "用户已创建")

    def test_terms_checked_before_cap(self, ctx, _enable_cap):
        logger.info("=== [L] 服务条款先于验证码判定，不白耗 token ===")
        html = ctx.client.get("/register").get_data(as_text=True)
        resp = ctx.client.post("/register", data={
            "username": "capreg2", "password": DEFAULT_PASSWORD, "confirm": DEFAULT_PASSWORD,
            "csrf_token": csrf_of(html), "cap-token": _enable_cap.issue("cap-terms"),
        })
        expect(resp.status_code == 400, "未勾选条款返回 400")
        expect(_enable_cap.calls == [], "未勾选条款时不消耗 token")


class TestCapOAuth:
    def _setup_provider(self, monkeypatch):
        set_flags({key: True for key in FEATURE_KEYS})
        monkeypatch.setattr(config, "SITE_BASE_URL", "http://localhost")
        monkeypatch.setattr(config, "OAUTH_CFG",
                            {"providers": {"github": {"client_id": "cid", "client_secret": "secret"}}})
        monkeypatch.setattr(config, "OAUTH_ENABLED", True)

    def test_get_start_blocked(self, ctx, _enable_cap, monkeypatch):
        logger.info("=== [M] GET 发起授权被拒（拿不到 token）===")
        self._setup_provider(monkeypatch)
        resp = ctx.client.get("/oauth/github")
        expect(resp.status_code == 302, "拒绝后回登录页")
        expect("oauth_error=err_oauth_captcha" in resp.headers["Location"], "带上验证错误 key")
        expect(_enable_cap.calls == [], "未打 siteverify")

    def test_post_without_token_blocked(self, ctx, _enable_cap, monkeypatch):
        logger.info("=== [N] POST 无 token 被拒 ===")
        self._setup_provider(monkeypatch)
        html = ctx.client.get("/login").get_data(as_text=True)
        resp = ctx.client.post("/oauth/github", data={"csrf_token": csrf_of(html)})
        expect(resp.status_code == 302, "拒绝后回登录页")
        expect("err_oauth_captcha" in resp.headers["Location"], "错误 key 正确")

    def test_post_with_token_starts_flow(self, ctx, _enable_cap, monkeypatch):
        logger.info("=== [O] POST 带 token 跳授权页 ===")
        self._setup_provider(monkeypatch)
        html = ctx.client.get("/login").get_data(as_text=True)
        resp = ctx.client.post("/oauth/github", data={
            "csrf_token": csrf_of(html), "cap-token": _enable_cap.issue("cap-oauth"),
        })
        expect(resp.status_code == 302, "带 token 走 302")
        location = resp.headers["Location"]
        expect(location.startswith("https://github.com/login/oauth/authorize"), "跳到 Provider 授权页")
        expect("state=" in location, "授权 URL 含一次性 state")

    def test_bind_mode_skips_cap(self, ctx, _enable_cap, monkeypatch):
        logger.info("=== [P] 已登录绑定（link=1）不再重复验证 ===")
        self._setup_provider(monkeypatch)
        _create_user("capbind")
        resp = _login_post(ctx.client, "capbind", DEFAULT_PASSWORD,
                           token=_enable_cap.issue("cap-bind-login"))
        expect(resp.status_code in (200, 302), "已登录")
        expect(ctx.client.get("/user/capbind").status_code == 200, "会话已建立")
        calls_before = len(_enable_cap.calls)
        resp = ctx.client.get("/oauth/github?link=1")
        expect(resp.status_code == 302, "绑定入口直接跳授权页")
        expect("github.com/login/oauth/authorize" in resp.headers["Location"], "跳 Provider")
        expect(len(_enable_cap.calls) == calls_before, "绑定流程未额外消耗 token")


    def test_legacy_login_renders_post_form(self, ctx, _enable_cap, monkeypatch):
        logger.info("=== [Q] 旧版登录页的第三方入口是带 cap-token 的 POST 表单 ===")
        self._setup_provider(monkeypatch)
        html = ctx.client.get("/login").get_data(as_text=True)
        expect('action="/oauth/github"' in html, "入口指向 /oauth/github")
        expect("data-cap-oauth" in html, "表单标记了 token 注入钩子")
        expect('name="cap-token"' in html, "含 cap-token 隐藏域（不把 token 放 URL）")
        expect("<a class=\"oauth-btn\" href=\"/oauth/" not in html, "不再有裸露的 GET 授权链接")


class TestCapDisabled:
    def test_flag_off_allows_login_without_token(self, ctx):
        logger.info("=== [Q] 开关关闭时免验证 ===")
        set_flags({key: False for key in FEATURE_KEYS})
        cache.clear()
        try:
            html = ctx.client.get("/login").get_data(as_text=True)
            expect("<cap-widget" not in html, "登录页不渲染 widget")
            _create_user("capoff")
            resp = _login_post(ctx.client, "capoff", DEFAULT_PASSWORD)
            expect(resp.status_code in (200, 302), "免验证登录成功")
        finally:
            set_flags({key: True for key in FEATURE_KEYS})
            cache.clear()
            cache.clear()
