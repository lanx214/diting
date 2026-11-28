"""行为信号与好奇清单的唯一写入入口（2026-11-27）。

为什么要有这一层
----------------
阅读页上每行现在有四个动作：☆ 星标 / ? 好奇 / ✓ 已读 / ⊘ 不感兴趣。
它们做的事有两类：

1. **改上游状态**（标已读、加星标）—— 真相层在 Miniflux，`core.datasource` 负责；
2. **记本地信号**（好奇问题、四种动作的流水）—— 只在这里写。

把第 2 类收成一个函数的好处：`FeedSignal` 的 source 字段、时间戳语义、
"哪些动作进画像"的判断只有一处，将来画像提案（阶段 2）读的也是这一份数据。
★ 记账失败绝不打断主操作：星标成了却没记上流水，是「少一条证据」；
反过来因为记账失败把星标回滚，才是真丢东西。
"""
import logging

from django.utils import timezone

from .models import PROFILE_ACTIONS, SIGNAL_ACTIONS, Curiosity, FeedSignal

log = logging.getLogger(__name__)

ACTION_VALUES = {key for key, _label in SIGNAL_ACTIONS}


def record(entry, action: str, note: str = "", source: str = "reader"):
    """记一条行为信号；返回 FeedSignal 或 None（失败只 warning）。

    `entry` 是 `core.datasource.base.Entry`（或任何有 id / feed_id 的对象）。
    """
    if action not in ACTION_VALUES:
        # ★ 拼错的动作名宁可炸在开发期，也不要静默落一张读不懂的表
        raise ValueError("未知的信号动作：%r（可选：%s）"
                         % (action, ", ".join(sorted(ACTION_VALUES))))
    return record_for(entry.id, getattr(entry, "feed_id", 0), action,
                      note=note, source=source)


def record_for(entry_id, feed_id, action: str, note: str = "", source: str = "reader"):
    """同 `record()`，但只接受 id/feed_id —— 手工调级这类拿不到 Entry 对象的场景用。"""
    try:
        return FeedSignal.objects.create(
            entry_id=int(entry_id),
            feed_id=int(feed_id or 0),
            action=action,
            note=(note or "")[:200],
            source=source,
            ts=timezone.now(),
        )
    except Exception as exc:  # noqa: BLE001  记账失败不影响用户看到的结果
        log.warning("信号未记录 entry=%s action=%s：%s", entry_id, action, exc)
        return None


def remember(entry, question: str = "") -> Curiosity:
    """把一篇加入好奇清单（已存在则更新问题，不新增第二条）。

    ★ 快照标题/来源/链接：Miniflux 清掉老文章后，清单里还得看得出「这是哪篇」。
    """
    question = (question or "").strip()
    obj, _created = Curiosity.objects.update_or_create(
        entry_id=int(entry.id),
        defaults={
            "feed_id": int(getattr(entry, "feed_id", 0) or 0),
            "feed_title": (getattr(entry, "feed_title", "") or "")[:255],
            "title": (getattr(entry, "title", "") or "")[:500],
            "url": (getattr(entry, "url", "") or "")[:1000],
            "question": question,
            "published_at": getattr(entry, "published_at", None),
        },
    )
    return obj


def mark_done(curiosity_id: int) -> bool:
    """把一条好奇标成已消化。已消化的再点一次不报错（幂等）。"""
    try:
        obj = Curiosity.objects.get(pk=curiosity_id)
    except Curiosity.DoesNotExist:
        return False
    if obj.state != "done":
        obj.state = "done"
        obj.done_at = timezone.now()
        obj.save(update_fields=["state", "done_at"])
    return True


def profile_signals(queryset=None):
    """画像可用的信号（只含 PROFILE_ACTIONS）。阶段 2 的提案从这里读。"""
    qs = queryset if queryset is not None else FeedSignal.objects.all()
    return qs.filter(action__in=PROFILE_ACTIONS)
