"""公开笔记端到端测试（pytest + logging）。

覆盖：公开状态存储（file 后端持久化 / 幂等 / 改名迁移）、匿名访客读取
``/p/<u>/<id>`` 与 ``/api/v1/public/notes/<u>/<id>``、公开列表、取消公开与
删除笔记的联动清理、越权与功能开关门控。

运行：``pytest tests/test_public_notes.py``
"""
from __future__ import annotations

import json
import logging
import os

from app.core.feature_flags import get_all_features, set_flags
from app.core.notes import write_note
from app.core.visibility import (
    get_user_public_notes,
    is_note_public,
    public_note_entries,
    rename_user_note_visibility,
    set_note_public,
)
from support import create_note, csrf_from, expect, login, register_and_login

logger = logging.getLogger("rusin.tests.public_notes")

USER = "pubowner"
OTHER = "pubother"
CONTENT = "# 公开标题\n\n这是任何人都能看到的正文。"


def api_csrf(client) -> str:
    """取 JSON 接口的 CSRF 令牌（前端同样从 /auth/session 拿）。"""
    payload = client.get("/api/v1/auth/session").get_json()
    return payload["data"]["csrf"]


def publish_form(client, username: str, note_id: str, public: bool = True):
    """旧版编辑页的公开开关（表单 POST）。"""
    csrf = csrf_from(client, f"/user/{username}/{note_id}")
    return client.post(f"/user/{username}/{note_id}/publish",
                       data={"public": "1" if public else "0", "csrf_token": csrf})


class TestVisibilityModule:
    """A：存储层行为（幂等、持久化、改名迁移、列表排序）。"""

    def test_module_api(self, data_dir):
        logger.info("=== [A] visibility 模块 ===")
        expect(is_note_public(USER, "m1") is False, "初始未公开")
        expect(set_note_public(USER, "m1", True), "写入公开状态成功")
        expect(is_note_public(USER, "m1") is True, "公开后查询为真")

        first = get_user_public_notes(USER)["m1"]
        set_note_public(USER, "m1", True)
        expect(get_user_public_notes(USER)["m1"] == first, "重复公开不刷新公开时间（排序稳定）")

        path = os.path.join(str(data_dir), "note_visibility.json")
        expect(os.path.exists(path), "公开状态落盘 note_visibility.json")
        with open(path, "r", encoding="utf-8") as fh:
            stored = json.load(fh)
        expect(stored.get(USER, {}).get("m1") == first, "落盘内容与内存一致")

        set_note_public(USER, "m2", True)
        entries = public_note_entries()
        expect([e[1] for e in entries][:2] == ["m2", "m1"], "公开条目按公开时间倒序")

        expect(set_note_public(USER, "m1", False), "取消公开成功")
        expect(not is_note_public(USER, "m1") and is_note_public(USER, "m2"), "只影响目标笔记")

        expect(rename_user_note_visibility(USER, "renamed"), "改名迁移公开条目")
        expect(is_note_public("renamed", "m2") and not is_note_public(USER, "m2"),
               "迁移后旧用户名不再公开")
        expect(rename_user_note_visibility("nobody", "someone"), "无条目时迁移视为成功")
        # 清理模块级残留，避免污染后面的用例
        set_note_public("renamed", "m2", False)


class TestPublicNotesE2E:
    """B-F：旧版页面、JSON 接口、联动清理与门控。"""

    def test_publish_and_anonymous_read(self, ctx):
        logger.info("=== [B] 公开后匿名可读 ===")
        register_and_login(ctx.client, USER)
        note_id = create_note(ctx.client, USER, CONTENT)
        ctx.notes["public"] = note_id

        expect(ctx.anon.get(f"/p/{USER}/{note_id}").status_code == 404, "未公开时匿名访问 404")

        response = publish_form(ctx.client, USER, note_id, public=True)
        expect(response.status_code == 302, "所有者可切换公开状态")
        expect(is_note_public(USER, note_id), "公开状态已写入")

        page = ctx.anon.get(f"/p/{USER}/{note_id}")
        html = page.get_data(as_text=True)
        expect(page.status_code == 200, "匿名访客可打开公开页")
        expect("这是任何人都能看到的正文" in html, "公开页渲染出正文内容")
        expect(ctx.anon.get(f"/p/{USER}/{note_id}/").status_code == 200, "公开页接受尾斜杠")

        listing = ctx.client.get(f"/user/{USER}").get_data(as_text=True)
        expect(f'href="/p/{USER}/{note_id}"' in listing, "列表页出现公开标识链接")

    def test_json_api_public_detail_and_list(self, ctx):
        logger.info("=== [C] JSON 接口（匿名） ===")
        note_id = ctx.notes["public"]
        detail = ctx.anon.get(f"/api/v1/public/notes/{USER}/{note_id}")
        body = detail.get_json()
        expect(detail.status_code == 200 and body["ok"] is True, "匿名可读取公开笔记 JSON")
        expect(body["data"]["owner"] == USER and body["data"]["id"] == note_id, "返回归属与 ID")
        expect("这是任何人都能看到的正文" in body["data"]["html"], "返回渲染后的 HTML")
        expect(body["data"]["url"] == f"/p/{USER}/{note_id}", "返回稳定的公开地址")

        items = ctx.anon.get("/api/v1/public/notes").get_json()["data"]["items"]
        ids = [f"{row['owner']}/{row['id']}" for row in items]
        expect(f"{USER}/{note_id}" in ids, "公开列表包含该笔记")
        expect(any(row["excerpt"] for row in items if row["id"] == note_id), "列表带正文摘要")

    def test_permissions_and_isolation(self, ctx):
        logger.info("=== [D] 越权与私有笔记隔离 ===")
        note_id = ctx.notes["public"]
        register_and_login(ctx.client, OTHER)
        private_id = create_note(ctx.client, OTHER, "别人的私密内容")
        expect(ctx.anon.get(f"/p/{OTHER}/{private_id}").status_code == 404, "他人私有笔记匿名 404")
        expect(ctx.anon.get(f"/api/v1/public/notes/{OTHER}/{private_id}").status_code == 404,
               "私有笔记 JSON 同样 404")
        expect(publish_form(ctx.client, USER, note_id, public=False).status_code == 401,
               "非所有者不能切换公开状态")
        expect(is_note_public(USER, note_id), "越权请求未改变公开状态")
        # 退出登录，后续用例继续用 USER 的匿名视角
        ctx.client.post("/logout", data={"csrf_token": csrf_from(ctx.client, "/")})

    def test_unpublish_and_delete_cleanup(self, ctx):
        logger.info("=== [E] 取消公开与删除联动 ===")
        note_id = ctx.notes["public"]
        login(ctx.client, USER)

        expect(publish_form(ctx.client, USER, note_id, public=False).status_code == 302, "取消公开")
        expect(not is_note_public(USER, note_id), "公开状态已清除")
        expect(ctx.anon.get(f"/p/{USER}/{note_id}").status_code == 404, "取消公开后匿名立即 404")
        expect(ctx.anon.get(f"/api/v1/public/notes/{USER}/{note_id}").status_code == 404,
               "取消公开后 JSON 同样 404")

        expect(publish_form(ctx.client, USER, note_id, public=True).status_code == 302, "重新公开")
        expect(ctx.anon.get(f"/p/{USER}/{note_id}").status_code == 200, "重新公开后匿名可读")

        expect(write_note(USER, note_id, ""), "删除笔记（空内容即删除）")
        expect(not is_note_public(USER, note_id), "删除笔记级联清理公开条目")
        expect(ctx.anon.get(f"/p/{USER}/{note_id}").status_code == 404, "删除后公开页 404")

    def test_feature_flag_gate(self, ctx):
        logger.info("=== [F] 功能开关门控 ===")
        note_id = create_note(ctx.client, USER, "门控用例")
        set_note_public(USER, note_id, True)
        snapshot = {f["key"]: f["enabled"] for f in get_all_features()}

        try:
            set_flags({**snapshot, "public_notes": False})
            expect(ctx.anon.get(f"/p/{USER}/{note_id}").status_code == 404, "开关关闭时公开页 404")
            expect(ctx.anon.get(f"/api/v1/public/notes/{USER}/{note_id}").status_code == 403,
                   "开关关闭时接口 403")
            expect(ctx.anon.get("/api/v1/public/notes").status_code == 403,
                   "开关关闭时公开列表 403")
        finally:
            set_flags(snapshot)

        expect(ctx.anon.get(f"/p/{USER}/{note_id}").status_code == 200, "恢复开关后重新可读")
        write_note(USER, note_id, "")
