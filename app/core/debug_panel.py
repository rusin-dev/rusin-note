"""开发/排障诊断面板：仅在显式开启（--debug-panel / RUSIN_DEBUG_PANEL）时渲染。

把请求上下文、服务端耗时、人机验证（Cap）开关与端点、运行环境汇总为一个快照，
供模板 partial 可视化。因暴露内部信息，默认仅回环客户端可见
（RUSIN_DEBUG_PANEL_REMOTE=1 才放行远程）。密钥永远不进快照。
"""
from __future__ import annotations

import ipaddress
import time

from flask import g, has_request_context, request

from app.core import config
from app.core.storage import storage


def request_allowed() -> bool:
    """开关开启且客户端为回环（或显式允许远程）时才渲染面板。"""
    if not config.DEBUG_PANEL or not has_request_context():
        return False
    if config.DEBUG_PANEL_REMOTE:
        return True
    ip = getattr(g, "client_ip", "") or request.remote_addr or ""
    try:
        return ipaddress.ip_address(ip).is_loopback
    except ValueError:
        return False


def _request() -> dict:
    return {
        "method": request.method,
        "path": request.path,
        "client_ip": getattr(g, "client_ip", ""),
        "ip_source": getattr(g, "client_ip_source", ""),
        "remote_addr": request.remote_addr,
        "user": getattr(g, "current_user", None),
        "simple_mode": getattr(g, "simple_mode", False),
        "user_agent": (request.headers.get("User-Agent", "") or "")[:120],
    }


def _perf() -> dict:
    t0 = getattr(g, "debug_t0", None)
    server_ms = round((time.perf_counter() - t0) * 1000, 2) if t0 else None
    return {"server_ms": server_ms}


def _cap() -> dict:
    """人机验证快照：只放开关、端点与最近一次校验结论，密钥永不出现在这里。"""
    from app.core import cap

    out = {
        "required": cap.required(),
        "configured": cap.configured(),
        "endpoint": cap.api_endpoint(),
        "verify_url": cap.verify_url(),
        "timeout_s": config.CAP_TIMEOUT,
    }
    last = getattr(g, "debug_cap_verify", None)
    if last:
        out["last_verify"] = last
    return out


def _env() -> dict:
    from app.core.feature_flags import feature_enabled
    return {
        "storage": getattr(storage, "kind", "?"),
        "data_dir": config.DATA_DIR,
        "serverless": config.SERVERLESS,
        "secure_cookies": config.SECURE_COOKIES,
        "trusted_proxies": config.TRUSTED_PROXIES,
        "login_captcha": feature_enabled("login_captcha"),
        "cache_backend": "simple" if config.CACHE_ENABLED else "null",
        "lang": getattr(g, "lang", ""),
    }


def snapshot() -> dict:
    """汇总当前请求的诊断快照（仅开关开启时由 context processor 调用）。"""
    return {"request": _request(), "perf": _perf(), "cap": _cap(), "env": _env()}