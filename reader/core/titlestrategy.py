"""feed 级「标题策略」（正文 → 纯文本标题）。

纯展示层：开启后，该 feed 的列表标题改用「正文剥 HTML 后的纯文本摘要」，
解决「title 只写作者名、正文塞 description」的源（如 RSSHub 雪球 timeline）
在列表里可读性差的问题。

★ 与 translate.py 同构但更简：**没有后台任务、没有 LLM、没有回填** ——
  标题是在渲染列表行时当场算的，不落库、不改 Miniflux。
★ 默认关闭：`FeedTitleStrategy` 没行 / `enabled=False` 都算关。
"""
import html
import logging
import re

from django.utils.html import strip_tags

from core.models import FeedTitleStrategy

log = logging.getLogger(__name__)


def _plain_summary(raw, limit=80) -> str:
    """正文（HTML）→ 纯文本摘要：去标签、解实体、压空白，截断到 `limit` 字。

    ★ 与 titletext.clean_title 同源，但这里**刻意不 import titletext**：
      那份是「判定是否值得翻」的清洗口径（还带 CJK/拉丁统计），这里只要
      「可读的正文开头」这一个语义，直接 strip_tags + unescape 即可，
      避免把翻译判定的细节耦合进来。
    """
    text = strip_tags(str(raw or ""))
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + "…"


def title_for(entry) -> str:
    """给某条 entry 算「策略标题」：正文纯文本摘要。

    ★ 只在 feed 开了标题策略时才应被调用（调用方先查 enabled）；
      这里不管开关，只负责把正文转成可读的标题。
    ★ 正文为空时退回原始 title（宁可显示「作者名」也不显示空白）。
    """
    content = getattr(entry, "content", "") or ""
    summary = _plain_summary(content)
    return summary or (getattr(entry, "title", "") or "(无标题)")


def set_enabled(feed_id, enabled: bool) -> dict:
    """开 / 关某个 feed 的标题策略。返回与 app.js::postForm 约定的 {ok, ...}。"""
    row, _ = FeedTitleStrategy.objects.get_or_create(feed_id=int(feed_id))
    if row.enabled == enabled:
        return {"ok": True, "enabled": enabled, "already": True}
    row.enabled = enabled
    row.save(update_fields=["enabled", "updated_at"])
    log.info("标题策略 feed=%s %s", feed_id, "开" if enabled else "关")
    return {"ok": True, "enabled": enabled}


def enabled_feed_ids() -> set:
    """当前开了标题策略的 feed id 集合（一次查询，供列表行批量判断）。"""
    return set(FeedTitleStrategy.objects.filter(enabled=True)
               .values_list("feed_id", flat=True))
