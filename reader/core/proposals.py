"""画像提案（阶段 2 v1）：把攒下的信号做成一次「画像改写提案」，人工采纳才落盘。

定位
----
  信号层（core.signals：好奇 / 星标 / 已读 / 不感兴趣 / 调级）→ **本模块** →
  人在设置页看 diff 点「采纳」→ `Meta/interest-profile.md` 才被改写。

为什么必须人工
--------------
  · 画像只描述「她是谁、什么对她有价值」，L0–L3 判据属于分类配置；两者混装会让
    分级分层整体失效（2026-10-15 事故，见 scripts/verify_prompt_layering.py 头部）。
  · 机器写得出「看起来更懂她」的句子，却分不清那句话是不是在写判据 —— 人看 diff
    一眼能看出来，所以采纳权归人。
  · 不自动改写还带来一个好处：提案可以错、可以忽略，画像不会因为一次坏生成变脏。

触发节奏
--------
  `readiness()` 同时满足才认为「该提了」：距上次提案 ≥ `SIG_DAYS` 天 且 新增有效
  信号（PROFILE_ACTIONS：好奇+星标）≥ `MIN_SIGNALS` 条。手动点「立即生成」可越过
  这条闸（`force=True`），因为「我今天就想看看」是合理需求。
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta

from django.conf import settings
from django.utils import timezone

from core import costreport as cr
from core import jsontool, promptspec
from core.models import (PROFILE_ACTIONS, AppSetting, FeedSignal,
                         ProfileProposal)

log = logging.getLogger(__name__)

KIND = "profile_proposal"
POOL = cr.POOL_TRIAGE
SIG_DAYS = 14
MIN_SIGNALS = 30
LAST_KEY = "profile_proposal_at"
#: 画像长度护栏：太短说明生成失败，太长说明它又在写判据了
MIN_CHARS = 200
MAX_CHARS = 1200

_SYS = """你在维护一位研究者 RSS 阅读器里的「读者画像」文件。

画像的唯一用途：帮助分级模型判断「这条期刊文献值不值得她花时间读」。
画像只描述**她是谁、关注什么、在读什么刊**，绝不写 L0–L3 判据，也不写具体文章清单。

现在的画像如下：
---
{profile}
---

她的研究背景（不可改写的硬事实）：
- 方向：电子商务与信息系统；方法偏问卷/行为实验（PROCESS）+ 计量（Stata）
- 关注：消费者行为、用户需求、消费者认知、信息技术与消费者的交互；AI 相关但落点在消费场景
- 会读：MISQ、ISR、Management Science、Marketing Science、JMR、JCR、JCP、DSS、I&M 等
- 常从心理学/其他领域迁移机制到电商场景

根据下面这批**真实行为信号**，给出一版更新后的画像。规则：
1. 保留「她是谁 / 订阅的刊 / 领域词汇」三段结构，不要新增判据段落或文章清单；
2. 只在信号确实支持时才调整措辞（例如她反复星标某个子主题 → 把它写进关注范围）；
3. 总长控制在 300–900 字，宁短勿长；
4. 不确定的就别加——这版是给她 diff 用的，不是用来炫技的。

只回 JSON：{{"profile": "<更新后的完整画像 markdown>", "rationale": "<这次改了什么、依据哪些信号，80 字内>"}}
"""


def _last_at():
    row = AppSetting.objects.filter(key=LAST_KEY).first()
    if not row:
        return None
    try:
        return datetime.fromisoformat(row.value)
    except (TypeError, ValueError):
        return None


def _mark_last():
    AppSetting.objects.update_or_create(
        key=LAST_KEY,
        defaults={"value": timezone.now().isoformat(timespec="seconds")},
    )


def signal_digest(days: int = SIG_DAYS, limit: int = 12) -> dict:
    """把窗口内的行为信号压成一段可读摘要 + 一个可 JSON 化的结构。"""
    since = timezone.now() - timedelta(days=days)
    qs = FeedSignal.objects.filter(ts__gte=since)
    counts = {}
    for row in qs.values("action"):
        counts[row["action"]] = counts.get(row["action"], 0) + 1

    profile_qs = qs.filter(action__in=PROFILE_ACTIONS)
    curious = list(qs.filter(action="curious").order_by("-ts")[:limit])
    stars = list(qs.filter(action="star").order_by("-ts")[:limit])
    levels = list(qs.filter(action="level").order_by("-ts")[:limit])

    # 手工调级的幅度：升/降各多少 —— 这是「判据偏了」最直接的证据。
    # ★ 从信号 note（"手工调级 L{新}←L{旧}"）算，不用 EntryRating.rated_at：
    #   rated_at 是 auto_now_add，手工再调一次不会刷新它，按它统计会漏掉后来的纠正。
    import re as _re
    up = down = 0
    for row in qs.filter(action="level").values_list("note", flat=True):
        m = _re.match(r"手工调级 L(\d)←L(\d)", row or "")
        if not m:
            continue
        new_lv, old_lv = int(m.group(1)), int(m.group(2))
        if new_lv > old_lv:
            up += 1
        elif new_lv < old_lv:
            down += 1

    def _titles(rows):
        return [{"entry_id": r.entry_id, "note": r.note or "",
                 "feed_id": r.feed_id} for r in rows]

    text = [
        f"窗口：最近 {days} 天；新增信号 {qs.count()} 条（好奇 {counts.get('curious', 0)}、"
        f"星标 {counts.get('star', 0)}、已读 {counts.get('read', 0)}、"
        f"不感兴趣 {counts.get('not_interested', 0)}、调级 {counts.get('level', 0)}）。",
        f"手工调级：上调 {up} 次、下调 {down} 次。",
    ]
    if curious:
        text.append("最近的好奇（领域外但感兴趣）：" + "；".join(
            (r.note or f"entry:{r.entry_id}")[:60] for r in curious))
    if stars:
        text.append("最近的星标（领域内待深读）：" + "；".join(
            f"entry:{r.entry_id}" for r in stars))
    if levels:
        text.append("最近的调级备注：" + "；".join(
            (r.note or "")[:40] for r in levels if r.note))

    return {
        "days": days,
        "since": since.isoformat(timespec="seconds"),
        "counts": counts,
        "profile_signals": profile_qs.count(),
        "manual_up": up,
        "manual_down": down,
        "curious": _titles(curious),
        "stars": _titles(stars),
        "levels": _titles(levels),
        "text": "\n".join(text),
    }


def readiness(days: int = SIG_DAYS, min_signals: int = MIN_SIGNALS) -> dict:
    """该不该现在提一版？返回 {ready, reason, since_days, signals}。"""
    digest = signal_digest(days)
    last = _last_at()
    since_days = None if last is None else round(
        (timezone.now() - last).total_seconds() / 86400, 1)
    enough = digest["profile_signals"] >= min_signals
    cooled = last is None or since_days >= days
    if cooled and enough:
        return {"ready": True, "reason": "", "since_days": since_days,
                "signals": digest["profile_signals"], "digest": digest}
    parts = []
    if not cooled:
        parts.append(f"距上次提案才 {since_days} 天（需 ≥{days} 天）")
    if not enough:
        parts.append(f"新增有效信号 {digest['profile_signals']} 条（需 ≥{min_signals} 条）")
    return {"ready": False, "reason": "；".join(parts), "since_days": since_days,
            "signals": digest["profile_signals"], "digest": digest}


def _extract(text: str):
    for data in jsontool.iter_json(text):
        if isinstance(data, dict) and str(data.get("profile") or "").strip():
            return data
    return None


def generate(force: bool = False) -> dict:
    """生成一版提案（不落盘）。返回 {ok, id?, error?}。"""
    rd = readiness()
    if not rd["ready"] and not force:
        return {"ok": False, "error": rd["reason"] or "还没到提案的时候"}
    profile = promptspec.profile_text()
    if not profile.strip():
        return {"ok": False, "error": "画像文件是空的，先去设置页写一版再提案"}

    digest = rd["digest"]
    messages = [
        {"role": "system", "content": _SYS.format(profile=profile)},
        {"role": "user", "content": "行为信号如下：\n" + digest["text"]},
    ]
    res = cr.chat_recorded(KIND, messages, pool=POOL, temperature=0.3,
                           max_tokens=1500)
    if res.budget_stop:
        return {"ok": False, "error": "预算闸拦下（分级池今日额度用尽），没花钱"}
    if res.err:
        return {"ok": False, "error": f"模型调用失败：{res.err[:160]}"}

    data = _extract(res.text)
    if not data:
        return {"ok": False, "error": "模型输出里没有可解析的 profile 字段"}
    new = str(data["profile"]).strip()
    rationale = str(data.get("rationale") or "").strip()[:400]
    if len(new) < MIN_CHARS:
        return {"ok": False, "error": f"提案太短（{len(new)} 字），疑似生成失败"}
    if len(new) > MAX_CHARS:
        return {"ok": False, "error": f"提案太长（{len(new)} 字 > {MAX_CHARS}），可能又写成判据了"}
    if "L0" in new or "L3" in new:
        return {"ok": False, "error": "提案里出现 L0/L3 字样：画像不能写判据，已拒绝入库"}

    usage = res.usage or {}
    obj = ProfileProposal.objects.create(
        kind="profile", target_key="interest-profile",
        old_text=profile, new_text=new, rationale=rationale,
        evidence=json.dumps(digest, ensure_ascii=False)[:20000],
        model=(usage.get("model") or getattr(settings, "DEEPSEEK_MODEL", ""))[:64],
        cost_cny=(res.usage_row.cost_cny if res.usage_row is not None else None),
    )
    _mark_last()
    log.info("画像提案已生成 #%s（%d 字 → %d 字）", obj.pk, len(profile), len(new))
    return {"ok": True, "id": obj.pk}


def _profile_path():
    return settings.PROJECT_ROOT / "Meta" / "interest-profile.md"


def accept(pid: int) -> dict:
    """采纳：先备份旧文件（Meta/.history/），再写入。"""
    obj = ProfileProposal.objects.filter(pk=pid).first()
    if not obj:
        return {"ok": False, "error": "提案不存在"}
    if obj.status != "draft":
        return {"ok": False, "error": "这条提案已经处理过了"}

    p = _profile_path()
    try:
        from apps.prefs.views import _backup  # 复用设置页同一套历史备份
        backup = _backup(p)
    except Exception as exc:  # noqa: BLE001
        log.warning("采纳提案前备份失败：%s", exc)
        backup = ""
    try:
        p.write_text(obj.new_text.strip() + "\n", encoding="utf-8")
    except OSError as exc:
        return {"ok": False, "error": f"写画像失败：{exc}"}

    obj.status = "accepted"
    obj.decided_at = timezone.now()
    obj.save(update_fields=["status", "decided_at"])
    _mark_last()
    log.info("画像提案 #%s 已采纳（备份：%s）", pid, backup or "无")
    return {"ok": True, "backup": backup}


def reject(pid: int) -> dict:
    obj = ProfileProposal.objects.filter(pk=pid).first()
    if not obj:
        return {"ok": False, "error": "提案不存在"}
    if obj.status != "draft":
        return {"ok": False, "error": "这条提案已经处理过了"}
    obj.status = "rejected"
    obj.decided_at = timezone.now()
    obj.save(update_fields=["status", "decided_at"])
    return {"ok": True}


def pending(limit: int = 5):
    return ProfileProposal.objects.filter(status="draft").order_by("-id")[:limit]


def history(limit: int = 10):
    return ProfileProposal.objects.exclude(status="draft").order_by("-decided_at")[:limit]


def line_diff(old: str, new: str):
    """按行做最小 diff：返回 [(tag, text)]，tag ∈ same/add/del。

    只用于展示，别拿它做合并 —— 采纳是整篇替换。
    """
    import difflib
    a = old.splitlines()
    b = new.splitlines()
    if a == b:
        # 完全没变：unified_diff 会返回空，整页就成了一张白纸，
        # 还不如把原样列出来让人一眼确认「确实没改动」。
        return [("same", line) for line in a]
    out = []
    # n=1：带一行上下文，不然 diff 会变成「一堆孤立的 +/− 行」，
    # 看不出改动落在画像的哪个段落里。
    for line in difflib.unified_diff(a, b, lineterm="", n=1):
        if line.startswith(("+++", "---", "@@")):
            continue
        if line.startswith("+"):
            out.append(("add", line[1:]))
        elif line.startswith("-"):
            out.append(("del", line[1:]))
        else:
            out.append(("same", line[1:] if line.startswith(" ") else line))
    return out
