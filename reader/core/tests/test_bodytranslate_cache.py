# -*- coding: utf-8 -*-
"""正文译文「改 prompt 不作废」+「重译二次确认」的反证（2026-12-07）。

钉住两条**不会报错、只会悄悄错**的事故：

① 升 `PROMPT_VERSION` 后读路径一律判失效 → 全站中文凭空消失，用户划在译文上的
   批注跟着全部落不了位。现在只有 `CACHE_MIN_VERSION`（分段口径）能作废缓存。
② 重译确认只数「全部标记」→ 原文上的划线也被算进去，每次都弹框吓人；真正会
   受影响的只有锚在**译文**上的那几条。
"""
import json
from unittest.mock import patch

from django.test import TestCase

from core import bodytranslate as bt
from core import marks
from core.models import EntryBodyTranslation

CONTENT = ("<p>The quick brown fox jumps over the lazy dog.</p>"
           "<p>Second paragraph, long enough to be translated properly.</p>")
EID = 4242


def seed(version, status="done", content=CONTENT):
    """造一条正文译文缓存，返回段序列（units）。"""
    blocks, units, h, reason = bt.prepare(content)
    assert not reason, reason
    trans = {i: f"第 {i} 段的中文译文" for i in range(len(units))}
    EntryBodyTranslation.objects.update_or_create(
        entry_id=EID,
        defaults={"feed_id": 1, "source_hash": h,
                  # 复用真实落库函数：测试验的是「版本怎么判」，不是手搓 JSON
                  "chunks_json": bt._seg_payload(units, trans),
                  "chunk_count": len(trans), "status": status,
                  "prompt_version": version})
    return units


class PromptVersionDecoupled(TestCase):
    """PROMPT_VERSION 只作元数据，不再当失效闸门。"""

    def test_旧版prompt的译文仍然渲染(self):
        units = seed(bt.CACHE_MIN_VERSION)
        # 模拟「代码里的 prompt 又前进了一版」，而库里的译文还是上一版
        with patch.object(bt, "PROMPT_VERSION", bt.CACHE_MIN_VERSION + 1):
            got = bt.chunks_for_entry(EID, CONTENT)
        self.assertEqual(len(got), len(units), "改 prompt 不该让旧译文从页面消失")
        self.assertTrue(all(c["zh"] for c in got))

    def test_旧版prompt的已完成段仍可续翻(self):
        units = seed(bt.CACHE_MIN_VERSION, status="partial")
        with patch.object(bt, "PROMPT_VERSION", bt.CACHE_MIN_VERSION + 1):
            done = bt._completed_map(EID, CONTENT)
        self.assertEqual(set(done), set(range(len(units))),
                         "旧版段被当成未完成 → 会重复花钱重翻")

    def test_分段口径不兼容的旧缓存照样作废(self):
        seed(max(0, bt.CACHE_MIN_VERSION - 1))
        self.assertEqual(bt.chunks_for_entry(EID, CONTENT), [],
                         "低于 CACHE_MIN_VERSION 的 block_range 无法对齐，必须作废")

    def test_原文变了不渲染(self):
        seed(bt.PROMPT_VERSION)
        self.assertEqual(bt.chunks_for_entry(EID, CONTENT + "<p>新增一段。</p>"), [])

    def test_重译走force路径(self):
        with patch.object(bt, "trigger", return_value={"ok": True}) as m:
            bt.retranslate(EID)
        m.assert_called_once_with(EID, manual=True, force=True)

    def test_失败的重译不会被库里的done掩盖(self):
        """重译 0 段成功时不写库（旧译文保住），status 不能把它报成「完成」。"""
        seed(bt.PROMPT_VERSION)
        job = bt._job_for(EID)
        try:
            job.phase, job.running = "failed", False
            self.assertEqual(bt.status(EID)["phase"], "failed")
            job.phase, job.running = "canceled", False
            self.assertEqual(bt.status(EID)["phase"], "canceled")
        finally:
            # _jobs 是模块级字典，别把假状态漏给同进程的其他用例
            job.phase, job.running = "", False


class RetranslateWarning(TestCase):
    """重译前的提示只针对译文标记，别拿原文标记吓人。"""

    def _trans_anchor(self, seg=0, off=3, text="译文里的一句"):
        return json.dumps({"target": "trans", "seg": seg, "off": off,
                           "text": text}, ensure_ascii=False)

    def test_只数译文上的标记(self):
        marks.add_highlight("entry", str(EID), "原文里的一句")
        marks.add_highlight("entry", str(EID), "译文里的一句",
                            anchor=self._trans_anchor())
        marks.add_annotation("entry", str(EID), "批注在译文上",
                             anchor=self._trans_anchor(seg=1, off=0))
        w = marks.retranslate_warning("entry", str(EID))
        self.assertEqual((w["highlights"], w["annotations"], w["total"]), (1, 1, 2))
        self.assertIn("1 条划线", w["msg"])
        self.assertIn("1 条批注", w["msg"])
        # 「记录不会丢」必须写清楚，否则用户会以为批注被删了
        self.assertIn("未落位", w["msg"])
        self.assertIn("原文上的划线/批注不受影响", w["msg"])

    def test_没有译文标记时不打扰(self):
        marks.add_highlight("entry", str(EID), "纯原文划线")
        w = marks.retranslate_warning("entry", str(EID))
        self.assertEqual(w["total"], 0)
        self.assertEqual(w["msg"], "", "无译文标记时重译无损，不该弹确认框")
