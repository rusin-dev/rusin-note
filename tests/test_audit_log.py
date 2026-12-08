"""审计日志：采集、过滤与管理后台接口（pytest + logging）。

覆盖三件事：
- 采集：写请求落一条记录（用户名 / IP / 操作内容 / 时间），只读与失败请求不记；
- 过滤：IP 为 127.0.0.1 的记录不出现在后台列表里；
- 接口：``GET /api/v1/admin/audit-logs`` 仅管理员可读，非管理员 404。
"""
from __future__ import annotations

import logging

from app.core import audit, config
from support import DEFAULT_PASSWORD, expect, register_and_login

logger = logging.getLogger("rusin.tests.audit")

# 测试客户端默认 REMOTE_ADDR 是 127.0.0.1（会被过滤），写操作显式换成公网 IP
REMOTE = "203.0.113.7"


def _api_csrf(client) -> str:
    resp = client.get("/api/v1/auth/session")
    return resp.get_json()["data"]["csrf"]


def _audit_page(client, query: str = "", page: int = 1, per_page: int = 20) -> dict:
    resp = client.get("/api/v1/admin/audit-logs",
                      query_string={"q": query, "page": page, "per_page": per_page})
    return resp


class TestAuditCore:
    """存储与过滤逻辑（不经过 HTTP）"""

    def test_describe_maps_known_paths(self):
        logger.info("=== [A] 方法 + 路径 → 操作内容 ===")
        expect(audit.describe("POST", "/api/v1/notes") == "新建笔记", "POST /api/v1/notes → 新建笔记")
        expect(audit.describe("PUT", "/api/v1/notes/abc") == "保存笔记", "PUT 笔记 → 保存笔记")
        expect(audit.describe("DELETE", "/api/v1/notes/abc") == "删除笔记", "DELETE 笔记 → 删除笔记")
        expect(audit.describe("POST", "/api/v1/admin/features") == "保存功能开关", "功能开关保存")
        expect(audit.describe("POST", "/user/bob/note1/delete") == "删除笔记", "旧版删除笔记路由")
        # 未收录的路径回退为「方法 + 路径」，不丢记录
        expect(audit.describe("POST", "/plugin/whatever") == "POST /plugin/whatever", "未收录路径回退")

    def test_record_request_only_logs_successful_writes(self):
        logger.info("=== [B] 只记录已登录用户的成功写请求 ===")
        expect(audit.record_request("bob", REMOTE, "GET", "/api/v1/notes", 200) is None, "GET 不记录")
        expect(audit.record_request("bob", REMOTE, "POST", "/api/v1/notes", 400) is None, "4xx 不记录")
        expect(audit.record_request(None, REMOTE, "POST", "/api/v1/notes", 201) is None, "匿名不记录")
        expect(audit.record_request("bob", REMOTE, "POST", "/api/v1/markdown/render", 200) is None,
               "高频无审计价值的路径跳过")
        item = audit.record_request("bob", REMOTE, "POST", "/api/v1/notes", 201)
        expect(item is not None and item["action"] == "新建笔记", "成功写请求落一条记录")

    def test_list_logs_excludes_loopback(self):
        logger.info("=== [C] 列表过滤 127.0.0.1 ===")
        audit.record("alice", "登录", "127.0.0.1", "POST", "/api/v1/auth/login")
        audit.record("bob", "保存笔记", REMOTE, "PUT", "/api/v1/notes/x")

        page = audit.list_logs()
        ips = {item["ip"] for item in page["items"]}
        expect("127.0.0.1" not in ips, "127.0.0.1 的记录不出现在列表")
        expect(REMOTE in ips, "非回环 IP 的记录保留")
        expect("127.0.0.1" in page["excluded_ips"], "响应里声明被过滤的 IP")

        # 记录本身没丢：关掉过滤能查回来
        raw = audit.list_logs(include_excluded=True)
        expect(any(i["ip"] == "127.0.0.1" for i in raw["items"]), "过滤只作用于展示，记录仍留存")

    def test_list_logs_query_and_paging(self):
        logger.info("=== [D] 搜索与分页 ===")
        for i in range(3):
            audit.record(f"user{i}", "发布犇犇动态", f"198.51.100.{i}", "POST", "/api/v1/benben")

        page = audit.list_logs(query="user1")
        expect(page["total"] == 1 and page["items"][0]["user"] == "user1", "按用户名过滤")
        expect(audit.list_logs(query="犇犇")["total"] >= 3, "按操作内容过滤")

        first = audit.list_logs(per_page=2, page=1)
        second = audit.list_logs(per_page=2, page=2)
        expect(first["pages"] >= 2 and first["page"] == 1, "分页元数据正确")
        expect({i["id"] for i in first["items"]} & {i["id"] for i in second["items"]} == set(),
               "相邻两页不重复")
        # 最新记录在前
        times = [i["created_at"] for i in audit.list_logs(per_page=100)["items"]]
        expect(times == sorted(times, reverse=True), "按时间倒序")


class TestAuditAdminApi:
    """管理后台接口与端到端采集"""

    def test_write_operation_is_recorded(self, ctx, monkeypatch):
        logger.info("=== [E] 端到端：写操作被采集且 127.0.0.1 被排除 ===")
        register_and_login(ctx.client, "audit_admin")
        monkeypatch.setattr(config, "ADMIN_USERS", frozenset({"audit_admin"}))

        csrf = _api_csrf(ctx.client)
        resp = ctx.client.post("/api/v1/notes", json={}, headers={"X-CSRFToken": csrf},
                               environ_base={"REMOTE_ADDR": REMOTE})
        expect(resp.status_code == 201, f"新建笔记接口可用（{resp.status_code}）")

        page = _audit_page(ctx.client)
        expect(page.status_code == 200, "管理员可读审计日志")
        data = page.get_json()["data"]
        expect(data["total"] >= 1, "列表非空")
        item = data["items"][0]
        expect(item["user"] == "audit_admin", "记录带用户名")
        expect(item["ip"] == REMOTE, "记录带 IP 地址")
        expect(item["action"] == "新建笔记", "记录带操作内容")
        expect(bool(item["time"]) and bool(item["time_text"]), "记录带操作时间")

        # 本机回环产生的记录（注册/登录走默认 127.0.0.1）不应出现
        expect(all(i["ip"] != "127.0.0.1" for i in data["items"]), "127.0.0.1 记录已排除")

    def test_non_admin_gets_404(self, ctx, monkeypatch):
        logger.info("=== [F] 非管理员一律 404 ===")
        monkeypatch.setattr(config, "ADMIN_USERS", frozenset({"someone_else"}))
        resp = _audit_page(ctx.client)
        expect(resp.status_code == 404, f"非管理员返回 404（{resp.status_code}）")
        body = resp.get_json()
        expect(body["ok"] is False and body["code"] == "not_found", "返回 JSON not_found")

    def test_anonymous_gets_404(self, ctx, monkeypatch):
        logger.info("=== [G] 匿名访问同样 404 ===")
        monkeypatch.setattr(config, "ADMIN_USERS", frozenset({"audit_admin"}))
        resp = _audit_page(ctx.anon)
        expect(resp.status_code == 404, f"匿名返回 404（{resp.status_code}）")
