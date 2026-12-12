"""入口：python -m app（跨平台默认使用 waitress）

Linux 生产建议：gunicorn 'app.wsgi:app' -b 0.0.0.0:$PORT --workers 2 --threads 4

WAF（nginx + ModSecurity + OWASP CRS）的规则集下载与配置生成只在本入口执行，
这样 gunicorn 多 worker 不会重复下载；其它部署方式用 ``python -m app.core.waf``
手动供给。启动参数 ``--waf-refresh`` 强制重新下载并校验规则集。

启动参数 ``--debug-panel``（别名 ``--debug-for-run``）开启页面诊断面板：可视化
验证码答案/缺口、轨迹可疑度与置信度、IP 风控分、TTFB 等。因暴露敏感信息，默认
仅回环客户端可见，仅限本地排障。
"""
import os
import sys

from waitress import serve

from app import create_app
from app.core import config as cfg
from app.core import waf

_DEBUG_FLAGS = ("--debug-panel", "--debug-for-run")

# 回环主机名：白名单里含这些才算「本地访问得通」
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1", "[::1]"})


def _host_name(entry: str) -> str:
    """取白名单条目的主机名（去端口、去通配符，保留 IPv6 方括号）。"""
    host = str(entry).strip().lower()
    if host.startswith("*"):          # ``*`` 与 ``*.example.com`` 都不算回环
        return ""
    if host.startswith("["):          # ``[::1]:8080``
        return host.split("]", 1)[0] + "]"
    return host.split(":", 1)[0]      # ``note.rusin7.com:443`` → ``note.rusin7.com``


def host_guard_hint(port: int) -> str:
    """Host 白名单会挡住本地访问时返回提示文案，否则返回空串。

    只配了 ``site_base_url``/``RUSIN_SITE_URL`` 的部署，白名单里就只有那个域名，
    用 ``localhost``/``127.0.0.1`` 访问一律 400——而那个 400 页由旧版 Jinja 模板
    渲染（自带旧导航栏），很容易被误判成「UI 回退到旧版」。
    """
    hosts = tuple(getattr(cfg, "TRUSTED_HOSTS", ()) or ())
    if not hosts or "*" in hosts:
        return ""
    if any(_host_name(host) in _LOOPBACK_HOSTS for host in hosts):
        return ""
    shown = "、".join(hosts[:3])
    if len(hosts) > 3:
        shown += f" 等 {len(hosts)} 项"
    return (
        f"[提示] 已启用 Host 白名单（{shown}），用 http://localhost:{port}/ 访问会返回 400；"
        "该 400 页由旧版模板渲染，并非 UI 回退到旧版。\n"
        "       本地调试请设 RUSIN_TRUSTED_HOSTS=127.0.0.1,localhost，"
        "或清空 RUSIN_SITE_URL 后重启。"
    )


if __name__ == "__main__":
    if any(flag in sys.argv for flag in _DEBUG_FLAGS):
        os.environ["RUSIN_DEBUG_PANEL"] = "1"
        # python -m app 会先导入 app 包（config 已在导入期固化 DEBUG_PANEL），
        # 故此处直接回写模块属性，确保 create_app 与请求期读到开启状态
        cfg.DEBUG_PANEL = True
        print("[警告] 调试面板已开启：页面将暴露验证码答案/缺口、轨迹可疑度与 IP 风控分，"
              "仅限本地排障（默认仅回环可见）。", flush=True)
    app = create_app()
    port = int(os.environ.get("PORT", 8080))
    for line in waf.format_status(waf.provision_waf(force_download="--waf-refresh" in sys.argv)):
        print(line, flush=True)
    print(f"服务已启动：http://localhost:{port}/", flush=True)
    hint = host_guard_hint(port)
    if hint:
        print(hint, flush=True)
    serve(app, host="0.0.0.0", port=port)
