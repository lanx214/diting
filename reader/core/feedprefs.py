"""阅读模式默认：给单个源 / 整个分类定一种「视图 + 展开」组合。

★ 与 titlestrategy.py 同构：**纯展示层、无后台任务、无 LLM** —— 只决定
  「点开这个源时，列表怎么排、正文怎么展开」，不写 Miniflux、不进下游链路。
★ 只有两种模式（用户 2026-12-10 需求 3）：`list` = 列表 + 手风琴、
  `mag` = 杂志 + 覆盖。视图和展开**绑定**，不给人拆开选。
★ 三态语义用「有没有行」表达：没有这一级 → 看上一级 → 再看全局设置。
  解析优先级（用户 2026-12-10 需求 3）：
    1. URL 显式 `?layout=`（人在当下点了切换）—— 只管视图，最高，不落库；
    2. 单个源（`sel=feed:<id>`）自己的模式；
    3. 该源**所在分类**（`sel=cat:<id>` 就是它自己）的模式；
    4. 全局设置（layout 恒为 list 起步，reading_mode 走 settingkit）。
  见 `resolve_layout()` / `resolve_reading_mode()`，视图层不要自己再抄一遍。
"""
import logging

from core.models import ReadingPref

log = logging.getLogger(__name__)

# 允许的取值：空串 = 跟随上一级（前端菜单用同一个口径渲染 ✓）
MODES = ("", "list", "mag")
KINDS = ("feed", "cat")

# 模式 → (layout, reading_mode)：**唯一**的一处映射，别处不要硬编码组合。
PAIR = {"list": ("list", "accordion"), "mag": ("mag", "overlay")}
PAIR_REV = {pair: mode for mode, pair in PAIR.items()}

MODE_LABEL = {"": "跟随全局", "list": "列表 + 手风琴", "mag": "杂志 + 覆盖"}
KIND_LABEL = {"feed": "这个源", "cat": "整个分类"}


def _norm_mode(value) -> str:
    """把入参收敛到白名单；不认识的当「跟随上一级」，不抛。"""
    value = (value or "").strip().lower()
    return value if value in MODES else ""


def _norm_kind(kind) -> str:
    kind = (kind or "").strip().lower()
    return kind if kind in KINDS else ""


def _key(kind, target_id) -> str:
    return f"{kind}:{int(target_id)}"


def all_map() -> dict:
    """一次查全部行 → {"feed:12": "mag", "cat:3": "list"}。

    ★ 树渲染时给每个源/分类节点挂上（菜单要打 ✓），一次全表比逐节点查省得多。
      表非常小（只有人手动设过的节点才有行），全表取没有风险。
    """
    return {f"{row.kind}:{row.target_id}": row.mode or ""
            for row in ReadingPref.objects.all()}


def mode_of(kind, target_id) -> str:
    """取某一级的模式；没有行 → 空串（= 跟随上一级）。"""
    kind = _norm_kind(kind)
    if not kind:
        return ""
    try:
        tid = int(target_id)
    except (TypeError, ValueError):
        return ""
    row = ReadingPref.objects.filter(kind=kind, target_id=tid).first()
    return (row.mode or "") if row else ""


def set_mode(kind, target_id, mode) -> dict:
    """设某一级的模式；空串 = 删行（跟随上一级）。

    ★ 删行而不是存空串：「跟随」在语义上就是没有这一行，留着空行只会让表变脏，
      也让下面「feed 没行看分类」的判据分不清「显式跟随」和「没设过」。
    """
    kind = _norm_kind(kind)
    if not kind:
        return {"ok": False, "detail": "scope 只能是 feed / cat"}
    try:
        tid = int(target_id)
    except (TypeError, ValueError):
        return {"ok": False, "detail": "缺少有效的 target id"}

    want = _norm_mode(mode)
    if not want:
        ReadingPref.objects.filter(kind=kind, target_id=tid).delete()
        log.info("阅读模式 %s:%s 清空（跟随上一级）", kind, tid)
        return {"ok": True, "kind": kind, "target_id": tid, "mode": "",
                "detail": "已跟随上一级"}

    ReadingPref.objects.update_or_create(
        kind=kind, target_id=tid, defaults={"mode": want})
    log.info("阅读模式 %s:%s → %s", kind, tid, want)
    return {"ok": True, "kind": kind, "target_id": tid, "mode": want,
            "detail": f"{KIND_LABEL[kind]}：{MODE_LABEL[want]}"}


def resolve_layout(filters: dict, mode: str) -> str:
    """当前页面该用哪种视图：URL 显式 > 模式（源 / 分类）> list。"""
    return (_norm_layout(filters.get("layout"))
            or PAIR.get(_norm_mode(mode), ("", ""))[0]
            or "list")


def resolve_reading_mode(mode: str, global_mode: str) -> str:
    """当前页面该用哪种展开：模式（源 / 分类）> 全局设置 > overlay。"""
    return (PAIR.get(_norm_mode(mode), ("", ""))[1]
            or _norm_reading(global_mode)
            or "overlay")


def _norm_layout(value) -> str:
    value = (value or "").strip().lower()
    return value if value in ("list", "mag") else ""


def _norm_reading(value) -> str:
    value = (value or "").strip().lower()
    return value if value in ("overlay", "accordion") else ""
