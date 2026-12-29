"""「阅读模式」默认：一对绑定模式 / 三级生效 / 落库（2026-12-10 需求 3）。

守的是什么：
  1) **模式是一对**：list = 列表 + 手风琴、mag = 杂志 + 覆盖，不给人拆开选；
  2) **三级生效**：源自己的设置 > 所在分类 > 全局（`""` = 跟随上一级）；
  3) `set_mode` 的「跟随」= **删行**（不留空行，否则分不清「显式跟随」和
     「从没设过」，feed 没行时也就没法落到分类那级）；
  4) URL 显式 layout 仍然最高（人在当下点了切换），且不落库。
这些错了页面都不会报错，只会"设了不生效 / 生效了看不见"，所以必须在这一处钉住。
"""
from types import SimpleNamespace
from unittest.mock import patch

from django.core.cache import cache
from django.test import RequestFactory, SimpleTestCase, TestCase

from apps.reader import views
from core import feedprefs
from core.models import AppSetting, ReadingPref


class ResolvePureTest(SimpleTestCase):
    """纯函数层：模式 → (layout, reading_mode) 的唯一映射。"""

    def test_list_mode_is_list_plus_accordion(self):
        self.assertEqual(feedprefs.resolve_layout({}, "list"), "list")
        self.assertEqual(feedprefs.resolve_reading_mode("list", "overlay"), "accordion")

    def test_mag_mode_is_mag_plus_overlay(self):
        self.assertEqual(feedprefs.resolve_layout({}, "mag"), "mag")
        self.assertEqual(feedprefs.resolve_reading_mode("mag", "accordion"), "overlay")

    def test_url_layout_wins(self):
        self.assertEqual(feedprefs.resolve_layout({"layout": "list"}, "mag"), "list")
        self.assertEqual(feedprefs.resolve_layout({"layout": "mag"}, "list"), "mag")

    def test_follow_falls_back_to_global_defaults(self):
        self.assertEqual(feedprefs.resolve_layout({}, ""), "list")
        self.assertEqual(feedprefs.resolve_reading_mode("", "overlay"), "overlay")
        self.assertEqual(feedprefs.resolve_reading_mode("", "accordion"), "accordion")

    def test_dirty_values_never_leak(self):
        # 两侧都是脏值 → 落到兜底，不能把脏值原样吐给模板
        self.assertEqual(feedprefs.resolve_layout({"layout": "x"}, "y"), "list")
        self.assertEqual(feedprefs.resolve_reading_mode("y", "z"), "overlay")


class FiltersKeepUnsetLayoutTest(SimpleTestCase):
    """`_filters` 必须保留「没有显式指定」这一态。

    ★ 若这里把空串收敛成 list，源 / 分类默认永远无从生效 —— URL 一渲染就写死。
    """

    def test_empty_layout_stays_empty(self):
        req = RequestFactory().get("/", {"sel": "feed:7"})
        self.assertEqual(views._filters(req)["layout"], "")

    def test_explicit_layout_kept(self):
        req = RequestFactory().get("/", {"sel": "feed:7", "layout": "mag"})
        self.assertEqual(views._filters(req)["layout"], "mag")

    def test_bogus_layout_cleared(self):
        req = RequestFactory().get("/", {"sel": "feed:7", "layout": "huge"})
        self.assertEqual(views._filters(req)["layout"], "")


class SetModeTest(TestCase):
    def setUp(self):
        ReadingPref.objects.all().delete()

    def test_set_and_read(self):
        feedprefs.set_mode("feed", 5, "mag")
        self.assertEqual(feedprefs.mode_of("feed", 5), "mag")
        # 没设过的 = 跟随上一级
        self.assertEqual(feedprefs.mode_of("feed", 6), "")

    def test_cat_and_feed_coexist(self):
        feedprefs.set_mode("cat", 3, "list")
        feedprefs.set_mode("feed", 5, "mag")
        self.assertEqual(feedprefs.mode_of("cat", 3), "list")
        self.assertEqual(feedprefs.mode_of("feed", 5), "mag")

    def test_set_twice_updates_in_place(self):
        feedprefs.set_mode("feed", 5, "list")
        feedprefs.set_mode("feed", 5, "mag")
        self.assertEqual(ReadingPref.objects.filter(kind="feed", target_id=5).count(), 1)
        self.assertEqual(feedprefs.mode_of("feed", 5), "mag")

    def test_follow_deletes_row(self):
        feedprefs.set_mode("feed", 5, "mag")
        res = feedprefs.set_mode("feed", 5, "")
        self.assertTrue(res["ok"])
        self.assertFalse(ReadingPref.objects.filter(kind="feed", target_id=5).exists())

    def test_unknown_mode_degrades_to_follow(self):
        res = feedprefs.set_mode("feed", 5, "huge")
        self.assertTrue(res["ok"])
        self.assertEqual(feedprefs.mode_of("feed", 5), "")
        self.assertFalse(ReadingPref.objects.exists())

    def test_unknown_kind_rejected(self):
        self.assertFalse(feedprefs.set_mode("group", 1, "mag")["ok"])

    def test_all_map_keys_by_kind(self):
        feedprefs.set_mode("feed", 5, "mag")
        feedprefs.set_mode("cat", 3, "list")
        self.assertEqual(feedprefs.all_map(), {"feed:5": "mag", "cat:3": "list"})


class ResolveInViewTest(TestCase):
    """`_resolve_reading`：源 > 分类 > 全局，URL 仍然最大。"""

    def setUp(self):
        cache.clear()
        AppSetting.objects.all().delete()
        ReadingPref.objects.all().delete()

    def test_feed_mode_wins(self):
        feedprefs.set_mode("feed", 9, "mag")
        filters, layout, mode = views._resolve_reading({"sel": "feed:9", "layout": ""})
        self.assertEqual((layout, mode), ("mag", "overlay"))
        # ★ 必须回写进 filters：_query_without / qs_mag / 模板都读这一份
        self.assertEqual(filters["layout"], "mag")

    def test_feed_falls_back_to_its_category(self):
        feedprefs.set_mode("cat", 3, "mag")
        with patch("core.treekit.cat_of", return_value=3):
            _, layout, mode = views._resolve_reading({"sel": "feed:9", "layout": ""})
        self.assertEqual((layout, mode), ("mag", "overlay"))

    def test_feed_own_mode_beats_category(self):
        feedprefs.set_mode("cat", 3, "mag")
        feedprefs.set_mode("feed", 9, "list")
        with patch("core.treekit.cat_of", return_value=3):
            _, layout, mode = views._resolve_reading({"sel": "feed:9", "layout": ""})
        self.assertEqual((layout, mode), ("list", "accordion"))

    def test_cat_scope_uses_its_own_setting(self):
        feedprefs.set_mode("cat", 3, "list")
        _, layout, mode = views._resolve_reading({"sel": "cat:3", "layout": ""})
        self.assertEqual((layout, mode), ("list", "accordion"))

    def test_multi_source_scopes_follow_global(self):
        feedprefs.set_mode("feed", 9, "mag")
        feedprefs.set_mode("cat", 3, "mag")
        for sel in ("group:1", "all", "starred"):
            _, layout, mode = views._resolve_reading({"sel": sel, "layout": ""})
            self.assertEqual((layout, mode), ("list", "overlay"), sel)

    def test_explicit_url_beats_every_mode(self):
        feedprefs.set_mode("feed", 9, "mag")
        _, layout, _ = views._resolve_reading({"sel": "feed:9", "layout": "list"})
        self.assertEqual(layout, "list")

    def test_category_lookup_failure_degrades_to_global(self):
        feedprefs.set_mode("cat", 3, "mag")
        with patch("core.treekit.cat_of", side_effect=RuntimeError("miniflux down")):
            _, layout, mode = views._resolve_reading({"sel": "feed:9", "layout": ""})
        self.assertEqual((layout, mode), ("list", "overlay"))


class AnnotateTreeTest(SimpleTestCase):
    """树上三件套：`pref_mode`（本级）/ `pref_eff`（生效）/ `pref_src`（来源）。"""

    def _tree(self):
        feeds = [SimpleNamespace(id=9), SimpleNamespace(id=10)]
        return [SimpleNamespace(id=3, feeds=feeds)]

    def test_feed_inherits_from_cat(self):
        tree = self._tree()
        with patch("core.feedprefs.all_map", return_value={"cat:3": "mag"}):
            views._annotate_feed_prefs(tree)
        cat = tree[0]
        self.assertEqual((cat.pref_mode, cat.pref_eff, cat.pref_src), ("mag", "mag", "cat"))
        for f in cat.feeds:
            self.assertEqual((f.pref_mode, f.pref_eff, f.pref_src), ("", "mag", "cat"))

    def test_feed_override_keeps_cat_intact(self):
        tree = self._tree()
        with patch("core.feedprefs.all_map",
                   return_value={"cat:3": "mag", "feed:9": "list"}):
            views._annotate_feed_prefs(tree)
        f9, f10 = tree[0].feeds
        self.assertEqual((f9.pref_mode, f9.pref_eff, f9.pref_src), ("list", "list", "feed"))
        self.assertEqual((f10.pref_mode, f10.pref_eff, f10.pref_src), ("", "mag", "cat"))
        self.assertEqual(tree[0].pref_eff, "mag")

    def test_no_settings_anywhere(self):
        tree = self._tree()
        with patch("core.feedprefs.all_map", return_value={}):
            views._annotate_feed_prefs(tree)
        for f in tree[0].feeds:
            self.assertEqual((f.pref_mode, f.pref_eff, f.pref_src), ("", "", ""))


class FeedPrefViewTest(TestCase):
    def setUp(self):
        ReadingPref.objects.all().delete()

    def test_post_feed_scope(self):
        r = self.client.post("/feed-pref", {"scope": "feed:5", "mode": "mag"})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["ok"])
        self.assertEqual(feedprefs.mode_of("feed", 5), "mag")

    def test_post_cat_scope(self):
        r = self.client.post("/feed-pref", {"scope": "cat:3", "mode": "list"})
        self.assertTrue(r.json()["ok"])
        self.assertEqual(feedprefs.mode_of("cat", 3), "list")

    def test_post_empty_mode_clears(self):
        feedprefs.set_mode("feed", 5, "mag")
        r = self.client.post("/feed-pref", {"scope": "feed:5", "mode": ""})
        self.assertTrue(r.json()["ok"])
        self.assertFalse(ReadingPref.objects.exists())

    def test_reject_unknown_kind(self):
        r = self.client.post("/feed-pref", {"scope": "group:1", "mode": "mag"})
        self.assertEqual(r.status_code, 400)
        self.assertFalse(r.json()["ok"])

    def test_reject_unknown_mode(self):
        r = self.client.post("/feed-pref", {"scope": "feed:5", "mode": "huge"})
        self.assertEqual(r.status_code, 400)
        self.assertFalse(ReadingPref.objects.exists())

    def test_reject_missing_payload(self):
        for payload in ({"mode": "mag"}, {"scope": "feed:5"},
                        {"scope": "feed", "mode": "mag"}, {"scope": "feed:x", "mode": "mag"}):
            self.assertEqual(self.client.post("/feed-pref", payload).status_code, 400,
                             payload)

    def test_post_only(self):
        self.assertEqual(self.client.get("/feed-pref").status_code, 405)
