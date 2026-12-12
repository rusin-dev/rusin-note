"""功能 App 注册入口（v4.0.0：Vue SPA 默认 + 旧 Jinja UI 可回退）。

默认注册：JSON API（/api/v1）→ 旧媒体地址兼容 → 内置静态资源 → SPA 静态壳。
SPA 的 web 蓝图含 ``/<path:path>`` catch-all，必须最后注册。

设置 ``RUSIN_LEGACY_UI=1`` 时改为注册旧版全部 HTML 蓝图（回滚、迁移比对与
现有 Jinja 端到端测试使用）；此时 JSON API 仍然可用，只是不注册 SPA 静态壳。

插件蓝图须先于 world_short，否则插件单段路由（/myplug）会被 /<id> 短链抢匹配。
"""
import os

from flask import Flask


def _register_legacy_html(app: Flask) -> None:
    """旧版 Jinja 页面蓝图（v4 之前的行为，用于回滚与测试）。"""
    from app.apps.admin.views import bp as admin_bp
    from app.apps.attachments.views import bp as attachments_bp
    from app.apps.auth.views import bp as auth_bp
    from app.apps.benben.views import bp as benben_bp
    from app.apps.comments.views import bp as comments_bp
    from app.apps.downloads.views import bp as downloads_bp
    from app.apps.email.views import bp as email_bp
    from app.apps.gitee_sync.views import bp as gitee_sync_bp
    from app.apps.home.views import bp as home_bp
    from app.apps.images.views import bp as images_bp
    from app.apps.notes.views import bp as notes_bp
    from app.apps.notifications.views import bp as notifications_bp
    from app.apps.oauth.views import bp as oauth_bp
    from app.apps.oauth_server.views import bp as oauth_server_bp
    from app.apps.org.views import bp as org_bp
    from app.apps.share.views import bp as share_bp
    from app.apps.static.views import bp as static_bp
    from app.apps.todos.views import bp as todos_bp
    from app.apps.twofa.views import bp as twofa_bp
    from app.apps.user.views import bp as user_bp
    from app.apps.wiki.views import bp as wiki_bp
    from app.apps.world.views import bp as world_bp

    app.register_blueprint(home_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(benben_bp)
    app.register_blueprint(static_bp)
    app.register_blueprint(notifications_bp)
    app.register_blueprint(gitee_sync_bp)
    app.register_blueprint(oauth_server_bp)
    app.register_blueprint(notes_bp)
    app.register_blueprint(images_bp)
    app.register_blueprint(attachments_bp)
    app.register_blueprint(user_bp)
    app.register_blueprint(share_bp)
    app.register_blueprint(world_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(comments_bp)
    app.register_blueprint(org_bp)
    app.register_blueprint(todos_bp)
    # 验证 / 认证：第三方登录、双因素、邮箱手机验证（各自独立 App）
    # 授权发起与回调在 flow.py（两种 UI 共用），绑定管理页只在旧版注册
    from app.apps.oauth.flow import bp as oauth_flow_bp
    app.register_blueprint(oauth_flow_bp)
    app.register_blueprint(oauth_bp)
    app.register_blueprint(twofa_bp)
    app.register_blueprint(email_bp)
    # 内置 Web wiki（/docs 公开 + /admin/wiki 管理）：须在插件与 world_short 之前
    app.register_blueprint(wiki_bp)
    # 公开笔记只读页（/p/<u>/<id>，匿名可访问）；SPA 模式下同址由前端路由接管
    from app.apps.public_notes.views import bp as public_notes_bp
    app.register_blueprint(public_notes_bp)
    # 桌面客户端下载页（/downloads 单段路由，同样须先于 world_short）
    app.register_blueprint(downloads_bp)
    # 插件蓝图：必须在 world_short 之前，否则单段路由会被 /<id> 短链抢匹配
    from app.core import plugins
    plugins.register_plugin_blueprints(app)
    # world_short 包含 /<id> 与 /<id>.md 的 catch-all 路由，必须最后
    from app.apps.world import short as world_short
    app.register_blueprint(world_short.bp)


def register_blueprints(app: Flask) -> None:
    from app.apps.api import bp as api_bp
    from app.apps.api.media import bp as legacy_media_bp

    # 1) JSON 接口：/api/v1/*
    app.register_blueprint(api_bp)
    # 2) 旧版媒体地址兼容：/image/<u>/<id>、/attachment/<u>/<id>
    #    （历史笔记正文写死这些路径；上传已迁到 /api/v1，这里只补读取）
    app.register_blueprint(legacy_media_bp)

    if os.environ.get("RUSIN_LEGACY_UI", "").strip().lower() in ("1", "true", "yes"):
        _register_legacy_html(app)
        return

    # 3) 第三方登录授权发起与回调：浏览器整页跳转，SPA 无法接管，必须在
    #    SPA catch-all 之前注册（含 CP OAuth 的 /auth/cpoauth/v1/callback）。
    #    旧版 UI 下由 _register_legacy_html 一并注册，避免重复注册同名蓝图。
    from app.apps.oauth.flow import bp as oauth_flow_bp
    app.register_blueprint(oauth_flow_bp)
    # 4) 内置静态资源：/favicon.ico、/image/<name>
    from app.apps.static.views import bp as static_bp
    app.register_blueprint(static_bp)
    # 5) SPA：/ 与任意前端路由（history 模式回退到 index.html），必须最后
    from app.apps.web.views import bp as web_bp
    app.register_blueprint(web_bp)
