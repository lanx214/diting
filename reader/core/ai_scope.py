"""AI 作用域：**哪些源允许调模型**。

★ 默认全关。只有 `FeedAi.enabled=True` 的源才走 LLM；其余源照常解析、照常进
  列表，评级落 `reason="default"`（零成本路径），不会因为关了就丢文章。
★ 缓存 15 秒：和 settingkit 同节奏。分级一轮会遍历 31 个源，逐条查库没必要；
  但改完开关要立刻生效，所以开关写入时主动 invalidate（不靠 TTL 过期）。
"""
import logging
import time

from core.models import FeedAi

log = logging.getLogger(__name__)

_TTL = 15.0
_cache = {"at": 0.0, "ids": frozenset()}


def invalidate() -> None:
    _cache["at"] = 0.0


def enabled_ids() -> frozenset:
    now = time.monotonic()
    if now - _cache["at"] > _TTL:
        try:
            _cache["ids"] = frozenset(
                FeedAi.objects.filter(enabled=True).values_list("feed_id", flat=True))
        except Exception as exc:  # noqa: BLE001  表还没迁移时不该把整个分级拖死
            log.warning("读 AI 作用域失败，按全关处理：%s", exc)
            _cache["ids"] = frozenset()
        _cache["at"] = now
    return _cache["ids"]


def enabled(feed_id) -> bool:
    try:
        fid = int(feed_id or 0)
    except (TypeError, ValueError):
        return False
    return fid in enabled_ids()


def set_enabled(feed_id, on: bool) -> bool:
    """写开关并立即失效缓存（不靠 TTL）。返回写入后的状态。"""
    row, _ = FeedAi.objects.update_or_create(
        feed_id=int(feed_id), defaults={"enabled": bool(on)})
    invalidate()
    log.info("AI 作用域：feed=%s enabled=%s", row.feed_id, row.enabled)
    return row.enabled
