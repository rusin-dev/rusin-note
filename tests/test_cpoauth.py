"""CP OAuth（cpoauth.com）登录 / 注册 / 绑定端到端测试（pytest + logging）。

覆盖：
- 凭据可由环境变量 ``RUSIN_OAUTH_CPOAUTH_*`` 注入，且总开关可被
  ``RUSIN_OAUTH_ENABLED`` 打开（无服务器部署路径）；
- 回调地址固定为 ``<site>/auth/cpoauth/v1/callback``，授权 URL 携带
  client_id / scope / state / S256 PKCE；
- 未注册用户回调后自动建号并登录；
- 已用密码注册的账号在登录态绑定后，可用 CP OAuth 登录同一账号；
- 同一 Provider 已绑定另一账号时拒绝换绑；
- 解绑保护：oauth_only 账号不允许解绑唯一凭据。

运行：``pytest tests/test_cpoauth.py``
"""
from __future__ import annotations

import logging
import os
import urllib.parse

import pytest

from app.apps.oauth import service
from app.core import config
from app.core.feature_flags import FEATURE_KEYS, set_flags
from app.core.store import get_user
from support import (
    DEFAULT_PASSWORD, csrf_from, expect, login, logout, register_and_login,
)

logger = logging.getLogger("rusin.tests.cpoauth")

CLIENT_ID = "9af1e89c-5378-461d-93da-8f298aba1b56"
# 测试只验证请求形状，密钥用假值：真实密钥只允许出现在 Vercel 环境变量里
CLIENT_SECRET = "test-client-secret"
BASE = "https://note.rusin7.com"
REDIRECT = f"{BASE}/auth/cpoauth/v1/callback"
PROFILE = {"uid": "cp-sub-1", "display": "luogu_master", "email": "cp@example.com",
           "avatar": "https://cdn.example.com/a.png"}


@pytest.fixture(autouse=True)
def _pin_site(monkeypatch):
    monkeypatch.setattr(config, "SITE_BASE_URL", BASE)
    set_flags({key: True for key in FEATURE_KEYS})


def _configure(monkeypatch):
    monkeypatch.setattr(config, "OAUTH_CFG", {
        "providers": {"cpoauth": {"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET}}})
    monkeypatch.setattr(config, "OAUTH_ENABLED", True)


def _stub_provider(monkeypatch, profile=None):
    monkeypatch.setattr(service, "exchange_code", lambda *a, **k: {"access_token": "at"})
    monkeypatch.setattr(service, "fetch_profile", lambda *a, **k: dict(profile or PROFILE))


def _set_register_password(enabled: bool) -> None:
    """切「普通注册」开关（其余功能保持全开，避免相互干扰）。"""
    stat = {key: True for key in FEATURE_KEYS}
    stat["register_password"] = enabled
    set_flags(stat)


def _state_of(response) -> str:
    query = urllib.parse.urlparse(response.headers["Location"]).query
    return urllib.parse.parse_qs(query).get("state", [""])[0]


class TestCPOAuth:
    """A-F：环境变量配置、授权 URL、自动注册、绑定、冲突与解绑保护。"""

    def test_env_credentials(self, monkeypatch):
        logger.info("=== [A] 环境变量注入凭据与总开关 ===")
        cfg = {"providers": {}}
        for name, value in {
            "RUSIN_OAUTH_ENABLED": "1",
            "RUSIN_OAUTH_CPOAUTH_CLIENT_ID": CLIENT_ID,
            "RUSIN_OAUTH_CPOAUTH_CLIENT_SECRET": CLIENT_SECRET,
        }.items():
            monkeypatch.setenv(name, value)
        config._apply_oauth_env(cfg)
        entry = cfg["providers"]["cpoauth"]
        expect(entry["client_id"] == CLIENT_ID, "client_id 从环境变量注入")
        expect(entry["client_secret"] == CLIENT_SECRET, "client_secret 从环境变量注入")
        expect(config._env_flag("RUSIN_OAUTH_ENABLED", False) is True, "总开关可由环境变量打开")

    def test_authorize_url_and_redirect(self, monkeypatch):
        logger.info("=== [B] 回调地址与授权 URL ===")
        _configure(monkeypatch)
        expect(service.redirect_uri("cpoauth") == REDIRECT,
               "回调地址固定为 /auth/cpoauth/v1/callback")
        expect(service.redirect_path("cpoauth") == "/auth/cpoauth/v1/callback",
               "redirect_path 已覆盖通用路径")

        url = service.build_authorize_url("cpoauth", REDIRECT, "st8", "challenge")
        query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        expect(url.startswith("https://www.cpoauth.com/oauth/authorize?"), "授权端点正确")
        expect(query["client_id"] == [CLIENT_ID], "携带 client_id")
        expect(query["redirect_uri"] == [REDIRECT], "redirect_uri 与登记地址一致")
        expect(query["scope"] == ["openid profile email"], "scope 含 openid/profile/email")
        expect(query["code_challenge_method"] == ["S256"], "使用 S256 PKCE")

    def test_auto_register_and_login(self, ctx, monkeypatch):
        logger.info("=== [C] 未注册用户授权后自动建号并登录 ===")
        _configure(monkeypatch)
        _stub_provider(monkeypatch)

        start = ctx.anon.get("/oauth/cpoauth")
        expect(start.status_code == 302, "发起授权 -> 302")
        expect(start.headers["Location"].startswith("https://www.cpoauth.com/oauth/authorize?"),
               "跳转到 CP OAuth 授权页")
        state = _state_of(start)
        expect(bool(state), "授权 URL 带 state")

        # 回调走 Provider 后台登记的固定路径
        callback = ctx.anon.get(f"/auth/cpoauth/v1/callback?code=abc&state={state}")
        expect(callback.status_code == 302, "固定回调路径 -> 302")
        expect(callback.headers.get("Set-Cookie", "").startswith("rusin_session="),
               "回调写入登录 Cookie")

        account = service.get_account("cpoauth", PROFILE["uid"])
        expect(account is not None, "CP OAuth 账号已绑定站内用户")
        user = get_user(account["username"]) or {}
        expect(user.get("oauth_only") is True, "自动注册账号标记为无密码")
        expect(user.get("display_name") == PROFILE["display"], "昵称取自 CP OAuth 用户名")
        ctx.cpoauth_username = account["username"]
        ctx.cpoauth_uid = PROFILE["uid"]

    def test_password_user_binds_then_oauth_login(self, ctx, monkeypatch):
        logger.info("=== [D] 密码账号绑定后可用 CP OAuth 登录同一账号 ===")
        _configure(monkeypatch)
        # 每个用例用独立的 CP OAuth sub，避免共享数据目录里的历史绑定互相干扰
        _stub_provider(monkeypatch, {**PROFILE, "uid": "cp-pw-uid"})
        register_and_login(ctx.client, "cp_pw_user")

        start = ctx.client.get("/oauth/cpoauth?link=1")
        expect(start.status_code == 302, "绑定模式发起授权 -> 302")
        state = _state_of(start)
        callback = ctx.client.get(f"/auth/cpoauth/v1/callback?code=abc&state={state}")
        expect(callback.status_code == 302, "绑定回调 -> 302")
        expect("/user/cp_pw_user/oauth" in callback.headers["Location"], "绑定成功回到绑定管理页")
        expect(service.get_account("cpoauth", "cp-pw-uid")["username"] == "cp_pw_user",
               "绑定指向当前登录账号")

        logout(ctx.client)
        start = ctx.client.get("/oauth/cpoauth")
        state = _state_of(start)
        login = ctx.client.get(f"/auth/cpoauth/v1/callback?code=abc&state={state}")
        expect(login.status_code == 302, "再次用 CP OAuth 登录 -> 302")
        page = ctx.client.get("/user/cp_pw_user/settings")
        expect(page.status_code == 200, "登录后可直接访问该账号的私有页面")

    def test_link_conflict_same_provider(self, ctx, monkeypatch):
        logger.info("=== [E] 同平台换绑需先解绑 ===")
        _configure(monkeypatch)
        register_and_login(ctx.client, "cp_conflict_user")
        service.link_account("cpoauth", "cp-old", "cp_conflict_user", "old")

        _stub_provider(monkeypatch, {"uid": "cp-new", "display": "new",
                                     "email": "", "avatar": ""})
        state = _state_of(ctx.client.get("/oauth/cpoauth?link=1"))
        resp = ctx.client.get(f"/auth/cpoauth/v1/callback?code=abc&state={state}")
        expect("err_oauth_already_linked" in resp.headers["Location"], "已绑定同平台账号时拒绝换绑")
        expect(service.get_account("cpoauth", "cp-old")["username"] == "cp_conflict_user",
               "原绑定保持不变")

    def test_unlink_needs_password(self, ctx, monkeypatch):
        logger.info("=== [F] 唯一凭据不允许解绑（无密码账号） ===")
        _configure(monkeypatch)
        _stub_provider(monkeypatch)
        state = _state_of(ctx.anon.get("/oauth/cpoauth"))
        ctx.anon.get(f"/auth/cpoauth/v1/callback?code=abc&state={state}")
        session = ctx.anon.get("/api/v1/auth/session").get_json()["data"]
        expect(session["authenticated"] is True, "CP OAuth 已建立会话")
        csrf = session["csrf"]

        resp = ctx.anon.post("/api/v1/auth/oauth/cpoauth/unlink",
                             headers={"X-CSRFToken": csrf})
        expect(resp.status_code == 409, "无密码且仅一条绑定时拒绝解绑")
        resp = ctx.anon.get("/api/v1/auth/oauth/accounts").get_json()["data"]
        expect([a["provider"] for a in resp["accounts"]] == ["cpoauth"], "绑定状态保持不变")

    def test_state_mismatch(self, ctx, monkeypatch):
        logger.info("=== [G] 固定回调路径同样校验 state ===")
        _configure(monkeypatch)
        _stub_provider(monkeypatch)
        ctx.anon.get("/oauth/cpoauth")
        resp = ctx.anon.get("/auth/cpoauth/v1/callback?code=abc&state=WRONG")
        expect(resp.status_code == 302, "state 错误 -> 重定向")
        expect("err_oauth_state" in resp.headers["Location"], "错误文案为 state 校验失败")

    def test_non_ascii_state_is_rejected(self, ctx, monkeypatch):
        logger.info("=== [G2] 非 ASCII state 不触发 500 ===")
        _configure(monkeypatch)
        _stub_provider(monkeypatch)
        ctx.anon.get("/oauth/cpoauth")
        resp = ctx.anon.get("/auth/cpoauth/v1/callback?code=abc&state=%E6%B5%8B%E8%AF%95")
        expect(resp.status_code == 302, "非 ASCII state 被安全拒绝而非 500")
        expect("err_oauth_state" in resp.headers["Location"], "返回 state 校验失败")

    def test_password_register_closed_keeps_oauth(self, ctx, monkeypatch):
        logger.info("=== [I] 关闭普通注册后：密码注册被拒、CP OAuth 仍可建号 ===")
        _configure(monkeypatch)
        _stub_provider(monkeypatch, {**PROFILE, "uid": "cp-closed-uid"})
        _set_register_password(False)

        # 旧版注册页：表单不再渲染，只留提示
        page = ctx.anon.get("/register")
        html = page.get_data(as_text=True)
        expect(page.status_code == 200, "注册页仍可访问（给出说明）")
        expect("关闭普通注册" in html, "页面提示普通注册已关闭")
        expect('name="username"' not in html, "密码注册表单已隐藏")

        # 旧版 POST 直接拒绝（CSRF 取自登录页，注册页此时不含令牌）
        csrf = csrf_from(ctx.anon, "/login")
        resp = ctx.anon.post("/register", data={
            "username": "cp_blocked", "password": DEFAULT_PASSWORD,
            "confirm": DEFAULT_PASSWORD, "agree_terms": "1", "csrf_token": csrf})
        expect(resp.status_code == 403, "旧版密码注册被拒（403）")
        expect(get_user("cp_blocked") is None, "未创建账号")

        # JSON 接口同样拒绝
        session = ctx.anon.get("/api/v1/auth/session").get_json()["data"]
        expect(session["features"].get("register_password") is False, "会话下发开关状态")
        resp = ctx.anon.post("/api/v1/auth/register", json={
            "username": "cp_blocked2", "password": DEFAULT_PASSWORD,
            "confirm": DEFAULT_PASSWORD, "agree_terms": True},
            headers={"X-CSRFToken": session["csrf"]})
        expect(resp.status_code == 403, "API 密码注册被拒（403）")
        expect(resp.get_json().get("code") == "register_disabled", "错误码为 register_disabled")
        expect(get_user("cp_blocked2") is None, "API 未创建账号")

        # CP OAuth 授权仍能自动建号并登录
        state = _state_of(ctx.anon.get("/oauth/cpoauth"))
        callback = ctx.anon.get(f"/auth/cpoauth/v1/callback?code=abc&state={state}")
        expect(callback.status_code == 302, "CP OAuth 回调 -> 302")
        account = service.get_account("cpoauth", "cp-closed-uid")
        expect(account is not None, "第三方注册未被关闭普通注册影响")
        who = ctx.anon.get("/api/v1/auth/session").get_json()["data"]
        expect(who["authenticated"] is True and who["user"]["name"] == account["username"],
               "第三方注册后直接登录")

    def test_password_login_still_works_when_register_closed(self, ctx, monkeypatch):
        logger.info("=== [J] 关闭普通注册不影响已有账号密码登录 ===")
        _configure(monkeypatch)
        register_and_login(ctx.client, "cp_keep_pw")
        logout(ctx.client)
        _set_register_password(False)

        resp = login(ctx.client, "cp_keep_pw")
        expect(resp.status_code in (200, 302), "老账号仍可用密码登录")
        page = ctx.client.get("/user/cp_keep_pw/settings")
        expect(page.status_code == 200, "登录态可用")

    def test_env_only_config_end_to_end(self, ctx, monkeypatch):
        logger.info("=== [H] 仅用环境变量完成一次完整登录 ===")
        monkeypatch.setenv("RUSIN_OAUTH_CPOAUTH_CLIENT_ID", CLIENT_ID)
        monkeypatch.setenv("RUSIN_OAUTH_CPOAUTH_CLIENT_SECRET", CLIENT_SECRET)
        cfg = {"providers": {}}
        config._apply_oauth_env(cfg)
        monkeypatch.setattr(config, "OAUTH_CFG", cfg)
        monkeypatch.setattr(config, "OAUTH_ENABLED", True)
        _stub_provider(monkeypatch, {"uid": "cp-env", "display": "envuser",
                                     "email": "", "avatar": ""})

        expect([p["key"] for p in service.available_providers()] == ["cpoauth"],
               "环境变量凭据使 Provider 可见")
        state = _state_of(ctx.anon.get("/oauth/cpoauth"))
        resp = ctx.anon.get(f"/auth/cpoauth/v1/callback?code=abc&state={state}")
        expect(resp.status_code == 302, "完整流程 -> 302")
        expect(service.get_account("cpoauth", "cp-env") is not None, "账号已创建并绑定")


class TestOAuthHttpClient:
    """HTTP 客户端：必须带显式 UA（Cloudflare 会拦 urllib 默认 UA，见 Error 1010）。"""

    def test_default_user_agent_is_set(self, monkeypatch):
        logger.info("=== [K] 所有 Provider 请求都带自定义 User-Agent ===")
        captured = {}

        class _Resp:
            headers = {}

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def read(self, _n=-1):
                return b"{}"

        def _fake_urlopen(req, timeout=None):
            captured["ua"] = req.get_header("User-agent")
            return _Resp()

        monkeypatch.setattr(service.urllib.request, "urlopen", _fake_urlopen)
        service._http("https://www.cpoauth.com/api/oauth/userinfo")
        ua = captured.get("ua") or ""
        expect(bool(ua), "请求带 User-Agent")
        expect("Python-urllib" not in ua, "不使用 urllib 默认 UA（会被 Cloudflare 403）")

    def test_caller_user_agent_wins(self, monkeypatch):
        logger.info("=== [L] 调用方显式 UA 优先（GitHub API 等有要求） ===")
        captured = {}

        class _Resp:
            headers = {}

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def read(self, _n=-1):
                return b"{}"

        def _fake_urlopen(req, timeout=None):
            captured["ua"] = req.get_header("User-agent")
            return _Resp()

        monkeypatch.setattr(service.urllib.request, "urlopen", _fake_urlopen)
        service._http("https://api.example.com/", headers={"User-Agent": "custom-agent/2"})
        expect(captured.get("ua") == "custom-agent/2", "显式 UA 覆盖默认值")


@pytest.mark.parametrize("password", [DEFAULT_PASSWORD])
def test_default_password_constant(password):
    """守卫：辅助函数默认口令未被改动（避免其他用例隐式失效）。"""
    expect(bool(password), "默认测试口令非空")
    expect(os.environ.get("RUSIN_STORAGE") == "file", "测试使用隔离的 file 后端")
