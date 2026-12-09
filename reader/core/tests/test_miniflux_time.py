"""Miniflux 数据源 `_to_entry` 的时间口径。

钉住「即将上映」类源（如 RSSHub maoyan/upcoming）的时间回退：
  published_at 被上游写成了上映日期（未来），必须回退到 created_at（真实抓取
  时间），否则这些条目在「全部文章」里按时间排到最上、显示成「xx 天后」。
"""
from datetime import datetime, timedelta

from django.test import SimpleTestCase
from django.utils import timezone

from core.datasource.miniflux import MinifluxDataSource, _FUTURE_GRACE


def _raw(pub, created):
    return {
        "id": 1,
        "feed_id": 49,
        "feed": {"id": 49, "title": "猫眼电影 - 即将上映"},
        "title": "沙丘3",
        "url": "https://maoyan.com/films/x",
        "published_at": pub,
        "created_at": created,
        "status": "unread",
        "starred": False,
        "author": "",
        "reading_time": 0,
        "content": "",
    }


class ToEntryFutureTimeTest(SimpleTestCase):
    def _entry(self, pub, created):
        return MinifluxDataSource._to_entry(_raw(pub, created))

    def test_future_published_at_falls_back_to_created(self):
        """上映日期在未来 → published_at 回退到 created_at。"""
        created = "2026-12-04T12:37:02+08:00"
        pub = "2026-12-31T00:00:00+08:00"          # 上映日期（未来）
        e = self._entry(pub, created)
        self.assertEqual(e.published_at, e.created_at)
        self.assertLess(e.published_at, timezone.now())

    def test_past_published_at_untouched(self):
        """正常源（发布时间在过去）→ published_at 保持原样，不回退。"""
        created = "2026-12-05T20:21:33+08:00"
        pub = "2026-12-05T17:22:59+08:00"           # 过去（正常）
        e = self._entry(pub, created)
        self.assertEqual(e.published_at.isoformat(), pub.replace("+08:00", "+08:00"))
        self.assertNotEqual(e.published_at, e.created_at)

    def test_within_grace_not_fallback(self):
        """未来但在容差内（<1 天）→ 不回退，留给时区/时钟漂移。"""
        created = "2026-12-06T00:00:00+08:00"
        now = timezone.now()
        # 未来 10 小时（< 1 天容差）
        pub_dt = now + timedelta(hours=10)
        e = self._entry(pub_dt.isoformat(), created)
        self.assertGreater(e.published_at, now)
        self.assertNotEqual(e.published_at, e.created_at)

    def test_missing_created_no_fallback(self):
        """没有 created_at 可回退时，保留原 published_at（哪怕在未来）。"""
        pub = "2026-12-31T00:00:00+08:00"
        e = self._entry(pub, None)
        self.assertEqual(e.published_at.isoformat(), pub)

    def test_grace_constant_is_one_day(self):
        self.assertEqual(_FUTURE_GRACE, timedelta(days=1))
