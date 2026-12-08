"""首屏性能优化：登录态提示 Cookie 的写入、清除与自愈。

SPA 首屏凭这个非 HttpOnly 的提示决定是否等待会话接口；它只表示"可能已登录"，
真正的权限判断仍走服务端会话。这里保证它与会话 Cookie 同生共死，并且在老会话
（提示 Cookie 上线前就登录了）访问 SPA 文档时能自动补上——否则已登录用户刷新
受保护页会先闪一下登录页，再被 guestOnly 规则甩到工作台。
"""
from app.core import config
from app.core.auth import (
    AUTH_HINT_COOKIE,
    clear_session_cookie,
    session_cookie_max_age,
    set_session_cookie,
)
from app.core.config import SESSION_COOKIE
from flask import g

from app.apps.web import views as web_views


class TestAuthHintCookie:
    def test_set_session_cookie_writes_hint(self, app):
        resp = app.response_class()
        set_session_cookie(resp, "dummy-token")
        cookies = resp.headers.getlist("Set-Cookie")

        assert any(c.startswith(f"{SESSION_COOKIE}=") and "HttpOnly" in c for c in cookies)
        assert any(c.startswith(f"{AUTH_HINT_COOKIE}=1") and "HttpOnly" not in c for c in cookies)

    def test_clear_session_cookie_removes_hint(self, app):
        resp = app.response_class()
        clear_session_cookie(resp)
        cookies = resp.headers.getlist("Set-Cookie")

        assert any(c.startswith(f"{SESSION_COOKIE}=") and "Max-Age=0" in c for c in cookies)
        assert any(c.startswith(f"{AUTH_HINT_COOKIE}=") and "Max-Age=0" in c for c in cookies)

    def test_max_age_follows_session_timeout(self, app, monkeypatch):
        monkeypatch.setattr(config, "SESSION_TIMEOUT_ENABLED", False)
        assert session_cookie_max_age() == config.COOKIE_MAX_AGE_DEFAULT

        monkeypatch.setattr(config, "SESSION_TIMEOUT_ENABLED", True)
        monkeypatch.setattr(config, "SESSION_TIMEOUT_SECONDS", 3600)
        assert session_cookie_max_age() == 3600


class TestAuthHintRepair:
    """SPA 文档响应补齐提示 Cookie（老会话 / 提示被清掉）。"""

    @staticmethod
    def _document_cookies(app, cookie_header: str, username: str | None):
        with app.test_request_context("/notes", headers={"Cookie": cookie_header}):
            g.current_user = username
            resp = app.response_class()
            web_views._with_auth_hint(resp)
            return resp.headers.getlist("Set-Cookie")

    def test_sets_hint_for_logged_in_request_without_hint(self, app):
        cookies = self._document_cookies(app, f"{SESSION_COOKIE}=valid-token", "alice")

        hint = [c for c in cookies if c.startswith(f"{AUTH_HINT_COOKIE}=1")]
        assert len(hint) == 1
        assert "HttpOnly" not in hint[0]

    def test_skips_when_hint_already_present(self, app):
        cookies = self._document_cookies(
            app, f"{SESSION_COOKIE}=valid-token; {AUTH_HINT_COOKIE}=1", "alice"
        )

        assert not [c for c in cookies if c.startswith(f"{AUTH_HINT_COOKIE}=")]

    def test_skips_for_anonymous(self, app):
        cookies = self._document_cookies(app, "", None)

        assert not [c for c in cookies if c.startswith(f"{AUTH_HINT_COOKIE}=")]
