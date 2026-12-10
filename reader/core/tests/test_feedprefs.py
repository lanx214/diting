"""feed 级「阅读默认」：三态语义 / 落库 / URL 优先级（2026-12-10 用户需求 2）。

守的是什么：
  1) `set_pref` 的三态 —— 空串 = 跟随全局；两项都空要**删行**（不留空行）；
  2) `_resolve_reading` 的优先级 —— URL 显式 layout > 当前源默认 > 全局 > 兜底
     （设了默认却不生效、或 URL 点了切换却被默认压回去，页面都不报错，
      所以必须在这一处钉住）；
  3) 只对**单源**生效：分类 / 分组 / 全部文章混着多个源，没有单一"默认视图"。
"""
from django.core.cache import cache
from django.test import RequestFactory, SimpleTestCase, TestCase

from apps.reader import views
from core import feedprefs
from core.models import AppSetting, FeedReadingPref


class ResolvePureTest(SimpleTestCase):
    """纯函数层：优先级口径（不碰数据库）。"""

    def test_url_layout_wins_over_feed_pref(self):
        pref = {"layout": "mag", "reading_mode": ""}
        self.assertEqual(feedprefs.resolve_layout({"layout": "list"}, pref), "list")

    def test_feed_pref_applies_when_url_silent(self):
        pref = {"layout": "mag", "reading_mode": ""}
        self.assertEqual(feedprefs.resolve_layout({"layout": ""}, pref), "mag")
        self.assertEqual(feedprefs.resolve_layout({}, pref), "mag")

    def test_fallback_is_list(self):
        self.assertEqual(feedprefs.resolve_layout({}, {}), "list")
        # 两侧都是脏值 → 落到兜底，不能把脏值原样吐给模板
        self.assertEqual(feedprefs.resolve_layout({"layout": "x"}, {"layout": "y"}), "list")

    def test_reading_mode_pref_over_global(self):
        self.assertEqual(
            feedprefs.resolve_reading_mode({"reading_mode": "accordion"}, "overlay"),
            "accordion")
        self.assertEqual(feedprefs.resolve_reading_mode({}, "overlay"), "overlay")
        self.assertEqual(
            feedprefs.resolve_reading_mode({"reading_mode": "x"}, "y"), "overlay")


class FiltersKeepUnsetLayoutTest(SimpleTestCase):
    """`_filters` 必须保留「没有显式指定」这一态。

    ★ 若这里把空串收敛成 list，"源默认 = 杂志"永远无从生效 —— URL 一渲染就写死。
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


class SetPrefTest(TestCase):
    def setUp(self):
        FeedReadingPref.objects.all().delete()

    def test_set_and_read(self):
        feedprefs.set_pref(5, layout="mag", reading_mode="accordion")
        self.assertEqual(feedprefs.get(5),
                         {"layout": "mag", "reading_mode": "accordion"})
        # 没设过的源 = 跟随全局
        self.assertEqual(feedprefs.get(6), {"layout": "", "reading_mode": ""})

    def test_partial_update_keeps_other_field(self):
        feedprefs.set_pref(5, layout="mag")
        feedprefs.set_pref(5, reading_mode="accordion")
        self.assertEqual(feedprefs.get(5),
                         {"layout": "mag", "reading_mode": "accordion"})

    def test_clear_both_deletes_row(self):
        feedprefs.set_pref(5, layout="mag", reading_mode="accordion")
        res = feedprefs.set_pref(5, layout="", reading_mode="")
        self.assertTrue(res["ok"])
        self.assertFalse(FeedReadingPref.objects.filter(feed_id=5).exists())

    def test_unknown_value_degrades_to_follow_global(self):
        feedprefs.set_pref(5, layout="huge", reading_mode="explode")
        self.assertEqual(feedprefs.get(5), {"layout": "", "reading_mode": ""})
        self.assertFalse(FeedReadingPref.objects.filter(feed_id=5).exists())


class ResolveInViewTest(TestCase):
    """`_resolve_reading`：单源用源默认、多源范围跟随全局、URL 仍然最大。"""

    def setUp(self):
        cache.clear()
        AppSetting.objects.all().delete()
        FeedReadingPref.objects.all().delete()

    def test_single_feed_pref_applies_and_is_written_back(self):
        feedprefs.set_pref(9, layout="mag", reading_mode="accordion")
        filters, layout, mode = views._resolve_reading({"sel": "feed:9", "layout": ""})
        self.assertEqual(layout, "mag")
        self.assertEqual(mode, "accordion")
        # ★ 必须回写进 filters：_query_without / qs_mag / 模板都读这一份
        self.assertEqual(filters["layout"], "mag")

    def test_other_scopes_follow_global(self):
        feedprefs.set_pref(9, layout="mag", reading_mode="accordion")
        for sel in ("cat:3", "group:1", "all", "starred"):
            _, layout, mode = views._resolve_reading({"sel": sel, "layout": ""})
            self.assertEqual(layout, "list", sel)
            self.assertEqual(mode, "overlay", sel)

    def test_explicit_url_beats_feed_pref(self):
        feedprefs.set_pref(9, layout="mag", reading_mode="accordion")
        # 人在杂志视图里点了「☰ 列表」→ URL 带 layout=list，必须立刻生效
        _, layout, _ = views._resolve_reading({"sel": "feed:9", "layout": "list"})
        self.assertEqual(layout, "list")


class FeedPrefViewTest(TestCase):
    def setUp(self):
        FeedReadingPref.objects.all().delete()

    def test_post_layout_only(self):
        r = self.client.post("/feed-pref", {"feed": "5", "layout": "mag"})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["ok"])
        self.assertEqual(feedprefs.get(5),
                         {"layout": "mag", "reading_mode": ""})

    def test_post_clear_one_field(self):
        feedprefs.set_pref(5, layout="mag", reading_mode="accordion")
        r = self.client.post("/feed-pref", {"feed": "5", "layout": ""})
        self.assertTrue(r.json()["ok"])
        self.assertEqual(feedprefs.get(5),
                         {"layout": "", "reading_mode": "accordion"})

    def test_reject_unknown_layout(self):
        r = self.client.post("/feed-pref", {"feed": "5", "layout": "huge"})
        self.assertEqual(r.status_code, 400)
        self.assertFalse(r.json()["ok"])
        self.assertFalse(FeedReadingPref.objects.filter(feed_id=5).exists())

    def test_reject_missing_payload(self):
        self.assertEqual(
            self.client.post("/feed-pref", {"feed": "5"}).status_code, 400)
        self.assertEqual(
            self.client.post("/feed-pref", {"layout": "mag"}).status_code, 400)

    def test_post_only(self):
        self.assertEqual(self.client.get("/feed-pref").status_code, 405)
