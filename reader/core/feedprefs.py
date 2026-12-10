"""feed 级「阅读默认」：默认视图（列表 / 杂志）与展开方式（覆盖式 / 手风琴）。

★ 与 titlestrategy.py 同构：**纯展示层、无后台任务、无 LLM** —— 只决定
  「点开这个源时，列表怎么排、正文怎么展开」，不写 Miniflux、不进下游链路。
★ 三态语义：空串 = 跟随全局（设置页的 `layout` 默认 / `reading_mode`）。
  `set_pref` 里两项都清空时**删行**，让「跟随全局」不留下永远为空的脏行。
★ 解析优先级（用户 2026-12-10 需求 2）：
    1. URL 显式 `?layout=`（人在当下点了切换）—— 最高，且不落库；
    2. 当前单源 (`sel=feed:<id>`) 的 per-feed 值；
    3. 全局设置（layout 恒为 list 起步，reading_mode 走 settingkit）。
  见 `resolve_layout()` / `resolve_reading_mode()`，视图层不要自己再抄一遍。
"""
import logging

from core.models import FeedReadingPref

log = logging.getLogger(__name__)

# 允许的取值：空串 = 跟随全局（前端菜单用同一个口径渲染三态 ✓）
LAYOUTS = ("", "list", "mag")
MODES = ("", "overlay", "accordion")

LAYOUT_LABEL = {"": "跟随全局", "list": "列表", "mag": "杂志"}
MODE_LABEL = {"": "跟随全局", "overlay": "覆盖式", "accordion": "手风琴"}


def _norm(value, allowed) -> str:
    """把入参收敛到白名单；不认识的当「跟随全局」，不抛。"""
    value = (value or "").strip().lower()
    return value if value in allowed else ""


def all_map() -> dict:
    """一次查全部行 → {feed_id: {"layout": ..., "reading_mode": ...}}。

    ★ 树渲染时给每个 feed 节点挂上（菜单要打 ✓），一次 IN/全表比逐源查省得多。
      表非常小（只有人手动设过的源才有行），全表取没有风险。
    """
    return {row.feed_id: {"layout": row.layout or "",
                          "reading_mode": row.reading_mode or ""}
            for row in FeedReadingPref.objects.all()}


def get(feed_id) -> dict:
    """取单个 feed 的默认；没有行返回空串（= 跟随全局）。"""
    try:
        row = FeedReadingPref.objects.filter(feed_id=int(feed_id)).first()
    except (TypeError, ValueError):
        return {"layout": "", "reading_mode": ""}
    if row is None:
        return {"layout": "", "reading_mode": ""}
    return {"layout": row.layout or "", "reading_mode": row.reading_mode or ""}


def set_pref(feed_id, layout=None, reading_mode=None) -> dict:
    """改一个 feed 的默认视图 / 展开方式（只改传进来的字段）。

    ★ `None` = 这个字段不动；`""` = 显式设成「跟随全局」。
    ★ 两项都空 → 删行（语义上等价于跟随全局，留着空行只会让表变脏）。
    """
    fid = int(feed_id)
    row = FeedReadingPref.objects.filter(feed_id=fid).first()
    cur = {"layout": row.layout or "", "reading_mode": row.reading_mode or ""} if row else {"layout": "", "reading_mode": ""}
    want = {
        "layout": cur["layout"] if layout is None else _norm(layout, LAYOUTS),
        "reading_mode": (cur["reading_mode"] if reading_mode is None
                         else _norm(reading_mode, MODES)),
    }
    if not want["layout"] and not want["reading_mode"]:
        if row is not None:
            row.delete()
            log.info("feed=%s 阅读默认全部清空（跟随全局）", fid)
        return {"ok": True, "layout": "", "reading_mode": "",
                "detail": "已跟随全局"}

    if row is None:
        row = FeedReadingPref(feed_id=fid)
    row.layout = want["layout"]
    row.reading_mode = want["reading_mode"]
    row.save()
    log.info("feed=%s 阅读默认 → layout=%s reading=%s", fid,
             want["layout"] or "全局", want["reading_mode"] or "全局")
    parts = []
    if layout is not None:
        parts.append("视图：" + LAYOUT_LABEL[want["layout"]])
    if reading_mode is not None:
        parts.append("展开：" + MODE_LABEL[want["reading_mode"]])
    return {"ok": True, "layout": want["layout"],
            "reading_mode": want["reading_mode"],
            "detail": "、".join(parts) or "已保存"}


def resolve_layout(filters: dict, pref: dict | None) -> str:
    """当前页面该用哪种视图：URL 显式 > 当前源默认 > list。"""
    return _norm(filters.get("layout"), LAYOUTS) or _norm((pref or {}).get("layout"), LAYOUTS) or "list"


def resolve_reading_mode(pref: dict | None, global_mode: str) -> str:
    """当前页面该用哪种展开方式：当前源默认 > 全局设置 > overlay。"""
    return _norm((pref or {}).get("reading_mode"), MODES) or _norm(global_mode, MODES) or "overlay"
