"""全站通知：发布 / 历史保留 / 排序 / 撤回 / 已读与未读小红点数据源（pytest + logging）。

覆盖：
- 存储层只存一份公告，连续发布不覆盖历史；
- 用户侧按发布时间倒序、时间统一 UTC+8；
- 撤回后用户不可见且未读数同步；
- 管理端接口仅超级管理员可用；
- 轻量未读数接口与通知页未读数一致（侧栏红点数据源）。
"""
from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest

from app.core import config
from app.core.storage import storage
from app.apps.notifications import service as notices
from support import expect, register_and_login

logger = logging.getLogger("rusin.tests.site_notices")

FIXED_TS = 1700000000  # UTC 2023-11-14 22:13:20 → UTC+8 2023-11-15 06:13:20
UTC8_TEXT = "2023-11-15 06:13:20"


def _freeze_time(monkeypatch, ts=FIXED_TS):
    monkeypatch.setattr(notices, "time", SimpleNamespace(time=lambda: ts))


def _reset_notice_storage():
    """每个用例独立通知数据（fixture 的 data_dir 是类级，不能靠目录隔离）"""
    storage.set("site_notices", [])
    storage.set("notice_reads", {})
    storage.set("notifications", {})


@pytest.fixture(autouse=True)
def _clean_notice_storage():
    _reset_notice_storage()


def _csrf(client) -> str:
    return client.get("/api/v1/auth/session").get_json()["data"]["csrf"]


def _post(client, path: str, payload: dict):
    return client.post(path, json=payload, headers={"X-CSRFToken": _csrf(client)})


class TestSiteNoticeService:
    def test_publish_history_and_utc8(self, monkeypatch):
        logger.info("=== [A] 连续发布保留历史，时间按 UTC+8 ===")
        _freeze_time(monkeypatch)
        first = notices.publish_notice("boss", "第一条", "正文 A")
        monkeypatch.setattr(notices, "time", SimpleNamespace(time=lambda: FIXED_TS + 60))
        second = notices.publish_notice("boss", "第二条", "正文 B")

        expect(bool(first) and bool(second), "两条通知都发布成功")
        expect(first["id"] != second["id"], "每条通知有独立 ID")
        all_items = notices.list_site_notices()
        expect(len(all_items) == 2, "历史通知没有被新通知覆盖")
        expect(all_items[0]["title"] == "第二条", "按发布时间倒序")
        expect(all_items[0]["time_text"] == "2023-11-15 06:14:20", "UTC+8 具体时间正确")

        expect(notices.list_site_notices()[1]["time_text"] == UTC8_TEXT,
               "UTC+8 显示不受服务器本地时区影响")

    def test_user_view_unread_and_read(self, monkeypatch):
        logger.info("=== [B] 用户侧未读数、已读状态 ===")
        _freeze_time(monkeypatch)
        a = notices.publish_notice("boss", "公告 A")
        notices.publish_notice("boss", "公告 B")

        items = notices.list_for_user("alice")
        expect(len(items) == 2 and all(i["kind"] == "site" for i in items), "用户看到两条全站通知")
        expect(items[0]["created_at"] >= items[1]["created_at"], "用户侧按时间倒序")
        expect(items[0]["time_text"] == UTC8_TEXT, "用户侧也带 UTC+8 时间")
        expect(notices.unread_count("alice") == 2, "未读数为 2")

        expect(notices.mark_read("alice", a["id"]), "单条标已读成功")
        expect(notices.unread_count("alice") == 1, "已读一条后未读数变 1")
        expect(notices.mark_all_read("alice"), "全部标已读成功")
        expect(notices.unread_count("alice") == 0, "全部已读后未读数归零")

    def test_withdraw_hides_and_updates_unread(self, monkeypatch):
        logger.info("=== [C] 撤回后用户不可见、未读数同步 ===")
        _freeze_time(monkeypatch)
        a = notices.publish_notice("boss", "要撤回的公告")
        notices.publish_notice("boss", "保留的公告")
        expect(notices.unread_count("bob") == 2, "撤回前未读 2 条")

        expect(notices.withdraw_notice(a["id"]), "撤回成功")
        items = notices.list_for_user("bob")
        expect(len(items) == 1 and items[0]["title"] == "保留的公告", "撤回的公告不再对用户展示")
        expect(notices.unread_count("bob") == 1, "撤回后未读数减 1")
        admin_items = notices.list_site_notices()
        expect(any(i["id"] == a["id"] and i["withdrawn"] for i in admin_items),
               "管理端仍保留撤回记录并标记状态")

    def test_personal_notices_still_visible(self, monkeypatch):
        logger.info("=== [D] 个人通知与全站通知合并 ===")
        _freeze_time(monkeypatch)
        notices.add("carol", "gitee_sync", "同步失败", "正文", dedupe="x")
        notices.publish_notice("boss", "全站公告")
        items = notices.list_for_user("carol")
        expect(len(items) == 2, "个人通知与全站通知都在")
        expect(all(i.get("time_text") == UTC8_TEXT for i in items), "两类通知都是 UTC+8 时间")
        expect({i["kind"] for i in items} == {"gitee_sync", "site"}, "保留通知类型区分")


class TestSiteNoticeApi:
    def test_admin_publish_list_and_user_view(self, ctx, monkeypatch):
        logger.info("=== [E] 管理端发布 → 用户端展示 ===")
        register_and_login(ctx.client, "boss_admin")
        monkeypatch.setattr(config, "ADMIN_USERS", frozenset({"boss_admin"}))

        resp = _post(ctx.client, "/api/v1/admin/notices", {
            "title": "系统维护公告", "body": "今晚 22:00 维护", "url": "/notes"
        })
        expect(resp.status_code == 201, f"发布成功（{resp.status_code}）")
        created = resp.get_json()["data"]["notice"]
        expect(created["publisher"] == "boss_admin" and len(created["time_text"]) == 19,
               "发布记录带发布人与 UTC+8 时间")

        listing = ctx.client.get("/api/v1/admin/notices")
        expect(listing.status_code == 200 and listing.get_json()["data"]["total"] == 1,
               "管理端列表可见该公告")

        user_page = ctx.client.get("/api/v1/notifications").get_json()["data"]
        expect(user_page["unread"] == 1, "发布后用户未读数为 1")
        expect(user_page["items"][0]["title"] == "系统维护公告", "用户端看到公告")
        expect(bool(user_page["items"][0]["time_text"]), "用户端带具体发布时间")
        expect(user_page["items"][0]["url"] == "/notes", "跳转地址透传到用户端，供 SPA 渲染可点击链接")
        unread_api = ctx.client.get("/api/v1/notifications/unread").get_json()["data"]
        expect(unread_api["unread"] == user_page["unread"], "红点数据源与页面一致")

        # 连续再发两条：历史不覆盖、按时间倒序
        _post(ctx.client, "/api/v1/admin/notices", {"title": "第二条"})
        _post(ctx.client, "/api/v1/admin/notices", {"title": "第三条"})
        data = ctx.client.get("/api/v1/notifications").get_json()["data"]
        expect(data["unread"] == 3, "连续发布后未读数为 3")
        expect([i["title"] for i in data["items"]] == ["第三条", "第二条", "系统维护公告"],
               "用户侧按发布时间从新到旧")

    def test_withdraw_and_mark_read(self, ctx, monkeypatch):
        logger.info("=== [F] 撤回 / 已读后红点消失 ===")
        register_and_login(ctx.client, "boss_admin_2")
        monkeypatch.setattr(config, "ADMIN_USERS", frozenset({"boss_admin_2"}))
        first = _post(ctx.client, "/api/v1/admin/notices", {"title": "撤回我"}).get_json()["data"]["notice"]
        second = _post(ctx.client, "/api/v1/admin/notices", {"title": "保留我"}).get_json()["data"]["notice"]

        resp = _post(ctx.client, f"/api/v1/admin/notices/{first['id']}/withdraw", {})
        expect(resp.status_code == 200, "撤回接口成功")
        titles = [i["title"] for i in ctx.client.get("/api/v1/notifications").get_json()["data"]["items"]]
        expect(titles == ["保留我"], "撤回后用户端不再展示")
        expect(ctx.client.get("/api/v1/notifications/unread").get_json()["data"]["unread"] == 1,
               "撤回后未读数同步下降")

        read = _post(ctx.client, "/api/v1/notifications/read", {"id": second["id"]})
        expect(read.get_json()["data"]["unread"] == 0, "标记已读后未读数归零")
        expect(ctx.client.get("/api/v1/notifications/unread").get_json()["data"]["unread"] == 0,
               "红点数据源同步归零，小红点消失")

        admin_items = ctx.client.get("/api/v1/admin/notices").get_json()["data"]["items"]
        expect(any(i["id"] == first["id"] and i["withdrawn"] for i in admin_items),
               "管理端保留撤回状态")

    def test_non_admin_cannot_publish_or_withdraw(self, ctx, monkeypatch):
        logger.info("=== [G] 非超级管理员一律 404 ===")
        monkeypatch.setattr(config, "ADMIN_USERS", frozenset({"somebody_else"}))
        expect(ctx.client.get("/api/v1/admin/notices").status_code == 404, "列表 404")
        expect(_post(ctx.client, "/api/v1/admin/notices", {"title": "x"}).status_code == 404,
               "发布 404")
        expect(_post(ctx.client, "/api/v1/admin/notices/abc/withdraw", {}).status_code == 404,
               "撤回 404")
