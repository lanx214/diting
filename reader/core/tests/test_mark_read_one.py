"""Ctrl/⌘+点击新标签页打开时同步标已读（2026-12-05）。

两块判据：
  1. 单条标已读端点：只动这一条、写回 Miniflux、已读条目不发空请求、
     写失败要给人话（与 `hx_mark_unread` 同一口径，只是方向相反）。
  2. 默认筛选：全部 / 分类 / 分组 / 单源无 `status` 参数时默认「未读」，
     星标默认「全部」——星标页是回看收藏，默认未读会让已读收藏凭空消失。
     侧栏跳转的 `nav_qs` 不带 `status`，否则从「所有文章」点进分类仍是 all。

★ 不用 Client()：真实 settings 的 ALLOWED_HOSTS 会挡 testserver，
  这里用 RequestFactory 直接打 view（同 test_mark_unread.py / test_fetch_full.py）。
"""
import json
from unittest import mock

from django.test import RequestFactory, SimpleTestCase, TestCase

from apps.reader import views as rv
from core.datasource.miniflux import MinifluxDataSource

EID = 93001
PATH = "/hx/mark-read/%s" % EID


def _body(resp):
    return json.loads(resp.content.decode("utf-8"))


class _Entry:
    def __init__(self, unread=True):
        self.id = EID
        self.unread = unread


class _DS:
    def __init__(self, missing=False, unread=True, boom=None):
        self.missing = missing
        self.unread = unread
        self.boom = boom
        self.read_calls = []

    def get_entry(self, entry_id):
        if self.missing:
            return None
        return _Entry(unread=self.unread)

    def mark_read(self, ids):
        self.read_calls.extend(ids)
        if self.boom:
            raise self.boom


def _post(ds, method="post"):
    req = getattr(RequestFactory(), method)(PATH, {})
    with mock.patch.object(rv, "get_datasource", return_value=ds):
        return rv.hx_mark_read_one(req, EID)


class MarkReadOneViewTest(TestCase):
    def test_unread_entry_is_written_once(self):
        ds = _DS()
        body = _body(_post(ds))
        self.assertTrue(body["ok"])
        self.assertEqual(ds.read_calls, [EID])
        self.assertEqual(body["entry_id"], EID)
        self.assertFalse(body["unread"])

    def test_already_read_entry_skips_upstream_write(self):
        """已读行只是"再开一次原文"，多发一次 PUT 会把 changed_at 无端推后。"""
        ds = _DS(unread=False)
        body = _body(_post(ds))
        self.assertTrue(body["ok"])
        self.assertEqual(ds.read_calls, [])

    def test_missing_entry_is_not_reported_as_success(self):
        ds = _DS(missing=True)
        body = _body(_post(ds))
        self.assertFalse(body["ok"])
        self.assertIn("条目不存在", body["error"])
        self.assertEqual(ds.read_calls, [])

    def test_upstream_error_is_readable(self):
        ds = _DS(boom=RuntimeError("miniflux: upstream 502"))
        body = _body(_post(ds))
        self.assertFalse(body["ok"])
        self.assertIn("标记为已读失败", body["error"])
        self.assertIn("upstream 502", body["error"])

    def test_get_is_rejected(self):
        ds = _DS()
        resp = _post(ds, method="get")
        self.assertEqual(resp.status_code, 405)
        self.assertEqual(ds.read_calls, [])


class DefaultStatusTest(SimpleTestCase):
    def _status(self, query=""):
        return rv._filters(RequestFactory().get("/" + query))["status"]

    def test_browse_scopes_default_to_unread(self):
        for query in ("", "?sel=all", "?sel=cat:3", "?sel=group:2", "?sel=feed:9"):
            with self.subTest(query=query):
                self.assertEqual(self._status(query), "unread")

    def test_starred_defaults_to_all(self):
        """星标页默认未读会把已读的收藏藏起来 —— 这是回看，不是收件箱。"""
        self.assertEqual(self._status("?sel=starred"), "all")

    def test_explicit_status_wins(self):
        self.assertEqual(self._status("?sel=all&status=all"), "all")
        self.assertEqual(self._status("?sel=starred&status=unread"), "unread")

    def test_invalid_status_falls_back_to_scope_default(self):
        self.assertEqual(self._status("?status=bogus"), "unread")
        self.assertEqual(self._status("?sel=starred&status=bogus"), "all")

    def test_nav_qs_drops_status_but_keeps_search_and_levels(self):
        """侧栏跳转必须重新取默认 status，否则"默认未读"只在刷新后成立。"""
        req = RequestFactory().get("/?sel=all&status=all&q=llm&levels=1,3")
        filters = rv._filters(req)
        with mock.patch.object(rv, "_tree", return_value=[]), \
             mock.patch.object(rv, "_fast_map", return_value={}):
            ctx = rv._tree_context(req, filters)
        self.assertIn("status=all", ctx["qs"])
        self.assertNotIn("status", ctx["nav_qs"])
        self.assertIn("q=llm", ctx["nav_qs"])
        self.assertIn("levels=1%2C3", ctx["nav_qs"])


class AppJsCtrlClickTest(SimpleTestCase):
    def test_ctrl_click_marks_row_read(self):
        """静态守卫：Ctrl/⌘+点击分支里必须同时打开新标签页**和**标已读。"""
        from pathlib import Path
        src = (Path(__file__).resolve().parents[2] / "static" / "app.js").read_text("utf-8")
        self.assertIn('window.open(url, "_blank");\n      markRowRead(row);', src)
        self.assertIn('postForm("/hx/mark-read/"', src)


class DatasourceTest(TestCase):
    def test_mark_read_still_uses_the_single_writer(self):
        ds = MinifluxDataSource(base_url="http://miniflux.local",
                                username="u", password="p")
        with mock.patch.object(ds, "_put") as put:
            ds.mark_read([EID])
        put.assert_called_once_with("/v1/entries", {
            "entry_ids": [EID], "status": "read"})
