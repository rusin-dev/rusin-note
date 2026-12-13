"""调试面板（--debug-panel / RUSIN_DEBUG_PANEL）端到端测试。

覆盖：默认关闭不渲染；回环开启后渲染并暴露人机验证（Cap）开关与端点；远程客户端
默认隐藏（RUSIN_DEBUG_PANEL_REMOTE 才放行）；性能与环境字段就位；密钥永不出现在面板里。

运行：``pytest tests/test_debug_panel.py``
"""
from __future__ import annotations

import logging

import pytest

from app.core import config
from support import expect

logger = logging.getLogger("rusin.tests.debug_panel")


@pytest.fixture(autouse=True)
def _restore_debug_flags():
    from app.core.feature_flags import get_all_features, set_flags
    flags = {f["key"]: f["enabled"] for f in get_all_features()}
    flags["login_captcha"] = True
    set_flags(flags)
    old = (config.DEBUG_PANEL, config.DEBUG_PANEL_REMOTE)
    config.DEBUG_PANEL = False
    config.DEBUG_PANEL_REMOTE = False
    yield
    config.DEBUG_PANEL, config.DEBUG_PANEL_REMOTE = old


class TestDebugPanel:
    def test_default_off(self, ctx):
        logger.info("=== [A] 默认关闭不渲染面板 ===")
        config.DEBUG_PANEL = False
        html = ctx.client.get("/login").get_data(as_text=True)
        expect("dbg-panel" not in html, "关闭时无面板容器")
        expect("DEBUG PANEL" not in html, "关闭时无面板标题")

    def test_loopback_shows_cap_config(self, ctx):
        logger.info("=== [B] 回环：面板暴露人机验证开关与端点 ===")
        config.DEBUG_PANEL = True
        html = ctx.client.get("/login").get_data(as_text=True)
        expect("dbg-panel" in html and "DEBUG PANEL" in html, "回环开启渲染面板")
        expect("endpoint" in html and "/siteverify" not in html, "有端点字段但不下发校验 URL 路径")
        expect("required" in html and "configured" in html, "有开关与配置状态字段")
        expect(config.CAP_SECRET == "" or config.CAP_SECRET not in html, "密钥不出现在面板里")

    def test_remote_hidden_unless_allowed(self, ctx):
        logger.info("=== [C] 远程默认隐藏，显式 remote 才放行 ===")
        config.DEBUG_PANEL = True
        ctx.client.environ_base["REMOTE_ADDR"] = "203.0.113.9"
        try:
            html = ctx.client.get("/login").get_data(as_text=True)
            expect("dbg-panel" not in html, "远程客户端默认不渲染面板")
            config.DEBUG_PANEL_REMOTE = True
            html = ctx.client.get("/login").get_data(as_text=True)
            expect("dbg-panel" in html, "显式 remote 后远程可见")
        finally:
            config.DEBUG_PANEL_REMOTE = False
            ctx.client.environ_base["REMOTE_ADDR"] = "127.0.0.1"

    def test_perf_and_env_fields(self, ctx):
        logger.info("=== [D] 性能与环境字段就位 ===")
        config.DEBUG_PANEL = True
        html = ctx.client.get("/login").get_data(as_text=True)
        for key in ("server_ms", "ttfb_ms", "dns_ms", "load_ms",
                    "storage", "data_dir", "client_ip"):
            expect(key in html, f"面板含字段 {key}")
