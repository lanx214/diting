"""单条判定队列（2026-12-08）：撞上「分级正在跑」时改排队，而不是报错。

钉四件事：
  1. 锁被占用时 rate_single 返回 busy=True（调用方据此改排队）；
  2. 同一条目不会重复入队（连点两下不判两遍、不花两份钱）；
  3. drain_queue 按入队顺序逐条判、结果回写到队列行；
  4. 单条失败不带走整条队列（后面的条目照常判）。
"""
from unittest import mock

from django.test import TestCase

from core import triage
from core.models import TriageQueue


class EnqueueTest(TestCase):
    def setUp(self):
        # 测试里不起消费线程：由用例显式调 drain_queue 才可控
        patcher = mock.patch.object(triage, "kick_queue", return_value=False)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_busy_when_lock_held(self):
        """分级在跑 → rate_single 不报普通错误，而是给 busy 标记。"""
        self.assertTrue(triage._RUN_LOCK.acquire(blocking=False))
        try:
            res = triage.rate_single(12345)
        finally:
            triage._RUN_LOCK.release()
        self.assertFalse(res["ok"])
        self.assertTrue(res.get("busy"))

    def test_dedupe(self):
        """同一条目重复入队 → 只有一行 pending（条件唯一索引 + 代码去重）。"""
        r1 = triage.enqueue_rate([101, 102], force=True)
        self.assertEqual(r1["queued"], 2)
        r2 = triage.enqueue_rate([102, 103], force=True)
        self.assertEqual(r2["queued"], 1)        # 只有 103 是新的
        self.assertEqual(r2["duplicate"], 1)
        self.assertEqual(TriageQueue.objects.filter(status="pending").count(), 3)

    def test_rejects_bad_ids(self):
        res = triage.enqueue_rate(["abc", 0, -3, None])
        self.assertFalse(res["ok"])
        self.assertEqual(TriageQueue.objects.count(), 0)

    def test_state_counts(self):
        triage.enqueue_rate([201], force=False)
        TriageQueue.objects.create(entry_id=202, status="running")
        st = triage.queue_state()
        self.assertEqual(st["pending"], 1)
        self.assertEqual(st["running"], 1)


class DrainTest(TestCase):
    def setUp(self):
        patcher = mock.patch.object(triage, "kick_queue", return_value=False)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_drain_order_and_result(self):
        triage.enqueue_rate([301, 302], force=False)
        seen = []

        def fake_rate(entry_id, force=False):
            seen.append(entry_id)
            return {"ok": True, "level": 2, "detail": f"判了 {entry_id}"}

        with mock.patch.object(triage, "_rate_single", side_effect=fake_rate):
            stats = triage.drain_queue()

        self.assertEqual(seen, [301, 302])       # 先进先出
        self.assertEqual(stats["rated"], 2)
        self.assertEqual(stats["left"], 0)
        rows = list(TriageQueue.objects.order_by("id"))
        self.assertEqual([r.status for r in rows], ["done", "done"])
        self.assertEqual([r.level for r in rows], [2, 2])
        self.assertEqual(rows[0].attempts, 1)

    def test_failure_does_not_block_queue(self):
        triage.enqueue_rate([401, 402], force=False)

        def flaky(entry_id, force=False):
            if entry_id == 401:
                raise RuntimeError("上游 502")
            return {"ok": True, "level": 1}

        with mock.patch.object(triage, "_rate_single", side_effect=flaky):
            stats = triage.drain_queue()

        self.assertEqual(stats["failed"], 1)
        self.assertEqual(stats["rated"], 1)
        first = TriageQueue.objects.get(entry_id=401)
        second = TriageQueue.objects.get(entry_id=402)
        self.assertEqual(first.status, "failed")
        self.assertIn("502", first.detail)
        self.assertEqual(second.status, "done")

    def test_force_flag_passed_through(self):
        triage.enqueue_rate([501], force=True)
        with mock.patch.object(triage, "_rate_single",
                               return_value={"ok": True, "level": 3}) as m:
            triage.drain_queue()
        m.assert_called_once_with(501, force=True)
