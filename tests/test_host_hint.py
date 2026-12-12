"""启动提示：Host 白名单挡住本地访问时给出排错指引（pytest + logging）。

只配 ``site_base_url``/``RUSIN_SITE_URL`` 的部署会把该域名自动加进 Host 白名单，
用 localhost 访问一律 400；而 400 页由旧版 Jinja 模板渲染，容易被误判成
「回退到旧版 UI」。这里校验提示的触发条件，避免误报（回环/通配符/空白名单）。

运行：``pytest tests/test_host_hint.py``
"""
from __future__ import annotations

import logging

from support import expect

from app import __main__ as entry
from app.core import config as cfg

logger = logging.getLogger("rusin.tests.host_hint")


class _Hosts:
    """临时替换 TRUSTED_HOSTS，退出时还原。"""

    def __init__(self, hosts):
        self.hosts = tuple(hosts)
        self.original = None

    def __enter__(self):
        self.original = cfg.TRUSTED_HOSTS
        cfg.TRUSTED_HOSTS = self.hosts
        return self

    def __exit__(self, *exc):
        cfg.TRUSTED_HOSTS = self.original
        return False


class TestHostGuardHint:
    def test_hint_when_only_site_domain(self):
        logger.info("=== 白名单只含站点域名时提示本地访问会 400 ===")
        with _Hosts(("note.rusin7.com",)):
            hint = entry.host_guard_hint(8080)
        expect("[提示]" in hint, "给出提示")
        expect("note.rusin7.com" in hint, "列出白名单条目")
        expect("http://localhost:8080/" in hint, "带上实际端口")
        expect("RUSIN_TRUSTED_HOSTS=127.0.0.1,localhost" in hint, "给出可复制的修复命令")
        expect("并非 UI 回退" in hint, "点明 400 页不是 UI 回退")

    def test_no_hint_when_loopback_trusted(self):
        logger.info("=== 白名单含回环地址时不提示 ===")
        for hosts in (
            ("127.0.0.1",),
            ("localhost",),
            ("127.0.0.1:8080",),
            ("[::1]:8080",),
            ("note.rusin7.com", "localhost"),
        ):
            with _Hosts(hosts):
                expect(entry.host_guard_hint(8080) == "", f"{hosts} 无需提示")

    def test_no_hint_for_wildcard_or_empty(self):
        logger.info("=== 通配符与空白名单不提示 ===")
        for hosts in ((), ("*",), ("*", "note.rusin7.com")):
            with _Hosts(hosts):
                expect(entry.host_guard_hint(8080) == "", f"{hosts} 无需提示")

    def test_hint_truncates_long_list(self):
        logger.info("=== 条目过多时折叠显示 ===")
        with _Hosts(("a.example.com", "b.example.com", "c.example.com", "d.example.com")):
            hint = entry.host_guard_hint(9000)
        expect("等 4 项" in hint, "超出 3 条时标注总数")

    def test_subdomain_wildcard_is_not_loopback(self):
        logger.info("=== *.localhost 之类子域通配不算回环 ===")
        with _Hosts(("*.example.com",)):
            expect(entry.host_guard_hint(8080) != "", "仍给出提示")
