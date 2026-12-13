"""Cap 人机验证（自托管 CAPTCHA）的服务端校验。

流程：前端 ``<cap-widget>`` 向 ``{CAP_URL}/{CAP_SITE_KEY}/`` 取得挑战，在浏览器里
完成工作量证明 + 浏览器指纹校验，拿到一次性 token（表单里是 ``cap-token`` 隐藏域，
SPA 里读 ``widget.token``）。本站后端在**产生任何副作用之前**把 token 交给
``/siteverify`` 复核——只有响应里 ``success`` 为 ``true`` 才放行。

约定（与 https://trycap.dev 的文档一致，不要臆造字段）：

- **fail closed**：缺 token、校验失败、超时、网络错误，一律拒绝；
- token 一次性、有效期 2 小时；重放由 Cap 服务端拒绝（``Token not found``），
  本站不额外缓存 token，避免多实例间状态不一致；
- 只认 ``success``；``riskFlags`` / ``behavior`` 等附加字段不参与放行判断；
- 站点公钥（``CAP_SITE_KEY``）是公开的，密钥（``CAP_SECRET``，``sk-`` 开头）
  只允许来自环境变量，绝不落盘、绝不进前端；也不是面板的 ``ADMIN_KEY``。
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request

from app.core import config
from app.core.feature_flags import feature_enabled
from app.core.logger import create_logger

logger = create_logger("cap")

# 表单/JSON 里可能出现的 token 字段名：widget 默认写 cap-token，SPA 用 cap_token
TOKEN_FIELDS = ("cap-token", "cap_token")

# 便于测试替换（单测里注入假的 HTTP 层，避免依赖外网）
_open = urllib.request.urlopen

# siteverify 是服务端到服务端的调用，但仍要带一个明确的 UA：
# cap 实例通常挂在 Cloudflare 后面，其 Browser Integrity Check 会把
# 「Python-urllib/x.y」直接 403（Error 1010: Access denied），而普通产品 UA 放行。
_USER_AGENT = "Rusin-Note/2.0 (+cap-siteverify)"

_config_warned = False


def configured() -> bool:
    """三项配置是否齐备（URL / 站点公钥 / 密钥）。"""
    return bool(config.CAP_URL and config.CAP_SITE_KEY and config.CAP_SECRET)


def required() -> bool:
    """当前是否必须通过人机验证：功能开关打开且配置齐备。

    开关打开但密钥缺失时**跳过**校验并告警：否则整个站点会因一个漏配的环境变量
    彻底无法登录，这个失败模式比暂时没验证码更糟。
    """
    global _config_warned
    if not feature_enabled("login_captcha"):
        return False
    if not configured():
        if not _config_warned:
            _config_warned = True
            logger.warning("[警告] login_captcha 已开启但 CAP_URL/CAP_SITE_KEY/CAP_SECRET "
                           "未配置齐全，人机验证暂时跳过（请补齐环境变量）")
        return False
    return True


def api_endpoint() -> str:
    """widget 的挑战端点：``{CAP_URL}/{CAP_SITE_KEY}/``，结尾斜杠不能省。"""
    if not (config.CAP_URL and config.CAP_SITE_KEY):
        return ""
    return f"{config.CAP_URL}/{config.CAP_SITE_KEY}/"


def verify_url() -> str:
    endpoint = api_endpoint()
    return f"{endpoint}siteverify" if endpoint else ""


def token_from(payload) -> str:
    """从表单（MultiDict）或 JSON dict 里取 token；取不到返回空串。"""
    if payload is None:
        return ""
    for field in TOKEN_FIELDS:
        try:
            value = payload.get(field)
        except Exception:  # noqa: BLE001 - 非 mapping 一律当作无 token
            return ""
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def verify(token: str) -> bool:
    """把 token 交给 Cap 服务端复核；任何异常路径都返回 False。"""
    if not token:
        return False
    url = verify_url()
    if not url or not config.CAP_SECRET:
        return False

    body = json.dumps({"secret": config.CAP_SECRET, "response": token}).encode("utf-8")
    request = urllib.request.Request(
        url, data=body, method="POST",
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": _USER_AGENT,
        },
    )
    try:
        with _open(request, timeout=config.CAP_TIMEOUT) as response:
            raw = response.read(64 * 1024)
    except urllib.error.HTTPError as exc:
        # 404 Token not found / 403 Token expired / 403 Invalid secret 都落到这里
        detail = ""
        try:
            detail = exc.read(300).decode("utf-8", "replace")
        except Exception:  # noqa: BLE001 - 响应体不可读不影响判定
            pass
        logger.warning(f"[警告] Cap 校验未通过（HTTP {exc.code}）{detail[:200]}")
        return False
    except Exception as exc:  # noqa: BLE001 - 超时/连接失败/证书错误统一拒绝
        logger.warning(f"[警告] Cap 服务不可用，请求被拒: {type(exc).__name__}: {exc}")
        return False

    try:
        data = json.loads(raw.decode("utf-8", "replace"))
    except ValueError:
        logger.warning("[警告] Cap 校验返回了非 JSON 响应")
        return False
    return isinstance(data, dict) and data.get("success") is True


def verify_payload(payload) -> bool:
    """业务路由的便捷入口：开关关闭时直接放行，否则校验载荷里的 token。"""
    if not required():
        return True
    return verify(token_from(payload))
