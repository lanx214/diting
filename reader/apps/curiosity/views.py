"""好奇清单（/curiosity/）与阅读页三个动作端点（2026-11-27）。

语义（用户 m00918 拍板，别自行"优化"）
--------------------------------------
- `?` 好奇：存一句**自己的问题** + **同时标已读** + 记 curious 信号。
  为什么必须标已读：好奇清单是「接下来要回来处理」的入口；留在未读里的话，
  下次翻 RSS 还会遇到同一篇，而且看不出自己标过（用户原话）。
- `✓` 已读：只标已读 + 记 read 信号。中性动作，不进画像。
- `⊘` 不感兴趣：标已读 + 记 not_interested 信号。**只记账、不进画像**——
  它太粗（"领域外"很容易被记成"不喜欢"），拿来训练会把画像越收越窄；
  将来留给「这个源要不要退订」的建议用（见 core/models.py 的 SIGNAL_ACTIONS）。
- 清单页**只读**：能看、能打开原文、能标「已消化」；作答/编辑闭环是阶段 1（接 AI）。

★ 顺带把 ``⊘`` 落成「把已有的好奇条目标成已消化」：同一篇又说不感兴趣了，
  清单里还挂着一条待深读，逻辑上说不通。
"""
import logging

from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_POST

from core import httpkit, signals
from core.datasource import get_datasource
from core.models import Curiosity

log = logging.getLogger(__name__)

STATE_FILTERS = [("open", "待深读"), ("done", "已消化"), ("all", "全部")]
STATE_KEYS = {key for key, _label in STATE_FILTERS}
# ★ 清单页一次最多列这么多条：好奇清单是"要处理的队列"，不是归档。
#   超过这个量说明该先消化，而不是继续加（分页等真用到了再加，别提前造）。
LIST_LIMIT = 500


def index(request):
    """清单页：纯读库，不碰 Miniflux、不调 LLM。"""
    state = (request.GET.get("state") or "open").strip()
    if state not in STATE_KEYS:
        state = "open"
    qs = Curiosity.objects.all()
    if state != "all":
        qs = qs.filter(state=state)
    qs = qs.only("id", "entry_id", "feed_title", "title", "url", "question",
                 "state", "created_at")
    # ★ 卡片计数用全表统计，不受当前筛选影响：那是"我还有多少没读"的答案。
    return render(request, "curiosity/list.html", {
        "rows": list(qs[:LIST_LIMIT]),
        "state": state,
        "state_filters": STATE_FILTERS,
        "open_n": Curiosity.objects.filter(state="open").count(),
        "done_n": Curiosity.objects.filter(state="done").count(),
        "total": Curiosity.objects.count(),
        "list_limit": LIST_LIMIT,
    })


def _mark_read(ds, entry_id: int, entry):
    """标已读；失败返回错误响应。返回 None 表示成功。"""
    try:
        ds.mark_read([entry_id])
    except Exception as exc:  # noqa: BLE001
        log.warning("标已读失败 entry=%s：%s", entry_id, exc)
        return httpkit.err("标已读失败：%s" % exc)
    return None


@require_POST
def ask(request, entry_id):
    """`?`：存问题（没有就留空）+ 标已读 + 记信号。"""
    ds = get_datasource()
    try:
        entry = ds.get_entry(entry_id)
    except Exception as exc:  # noqa: BLE001
        log.warning("好奇前读条目失败 entry=%s：%s", entry_id, exc)
        return httpkit.err("读取条目失败：%s" % exc)
    if entry is None:
        return httpkit.err("条目不存在")

    question = (request.POST.get("question") or "").strip()
    obj = signals.remember(entry, question)
    # ★ 信号先记：即使下面标已读失败，这条好奇也已经成立（本地是真的）。
    signals.record(entry, "curious", note=question)
    bad = _mark_read(ds, entry_id, entry)
    if bad is not None:
        # ★ 不静默成功：好奇记下了，但"从未读里消失"这件事没成，要说出来。
        return httpkit.err("已加入好奇清单，但标已读失败（下次刷新它还在未读里）")
    return httpkit.ok("已加入好奇清单", entry_id=entry_id, curiosity_id=obj.pk)


@require_POST
def mark_read(request, entry_id):
    """`✓`：只标已读，记中性信号。"""
    ds = get_datasource()
    try:
        entry = ds.get_entry(entry_id)
    except Exception as exc:  # noqa: BLE001
        log.warning("标已读前读条目失败 entry=%s：%s", entry_id, exc)
        return httpkit.err("读取条目失败：%s" % exc)
    if entry is None:
        return httpkit.err("条目不存在")
    bad = _mark_read(ds, entry_id, entry)
    if bad is not None:
        return bad
    signals.record(entry, "read")
    return httpkit.ok("已标记为已读", entry_id=entry_id)


@require_POST
def not_interested(request, entry_id):
    """`⊘`：标已读 + 记账（不进画像）。已有的好奇条目顺带标已消化。"""
    ds = get_datasource()
    try:
        entry = ds.get_entry(entry_id)
    except Exception as exc:  # noqa: BLE001
        log.warning("不感兴趣前读条目失败 entry=%s：%s", entry_id, exc)
        return httpkit.err("读取条目失败：%s" % exc)
    if entry is None:
        return httpkit.err("条目不存在")
    bad = _mark_read(ds, entry_id, entry)
    if bad is not None:
        return bad
    signals.record(entry, "not_interested")
    try:
        Curiosity.objects.filter(entry_id=entry_id, state="open").update(
            state="done", done_at=timezone.now())
    except Exception as exc:  # noqa: BLE001
        log.warning("好奇条目改状态失败 entry=%s：%s", entry_id, exc)
    return httpkit.ok("已标记不感兴趣", entry_id=entry_id)


@require_POST
def toggle(request, entry_id):
    """`✓` 的第二形态：已读行再点一次 = 退回未读（2026-11-27 用户要求）。

    ★ 为什么单独一个端点而不是让 `mark_read` 自己判断：语义不同。
      `read` 是「把它标成已读」这件事本身（幂等），`toggle` 是「翻一下」——
      前者重放无害，后者重放会来回跳。分开写，客户端也不用猜服务端现在是什么状态。
    ★ 只在**标已读**方向记 read 信号；退回未读是纠错动作，不是读者的新表态，
      记下来会把"我读过"的统计越记越多（减法留给阶段 2 的画像提案人工确认）。
    """
    ds = get_datasource()
    try:
        entry = ds.get_entry(entry_id)
    except Exception as exc:  # noqa: BLE001
        log.warning("切换已读前读条目失败 entry=%s：%s", entry_id, exc)
        return httpkit.err("读取条目失败：%s" % exc)
    if entry is None:
        return httpkit.err("条目不存在")
    if entry.unread:
        bad = _mark_read(ds, entry_id, entry)
        if bad is not None:
            return bad
        signals.record(entry, "read")
        return httpkit.ok("已标记为已读", entry_id=entry_id, unread=False)
    try:
        ds.mark_unread([entry_id])
    except Exception as exc:  # noqa: BLE001
        log.warning("标未读失败 entry=%s：%s", entry_id, exc)
        return httpkit.err("标记未读失败：%s" % exc)
    return httpkit.ok("已标记为未读", entry_id=entry_id, unread=True)


@require_POST
def set_question(request, pk):
    """清单页就地补/改问题（2026-11-27 阶段 1 的无 AI 部分）。

    ★ 为什么单独一个端点：`ask` 是「从阅读页收一条进来」，会连带标已读、记信号；
      这里只是**改一个字段**，重放无害、不该有别的副作用。
    """
    question = (request.POST.get("question") or "").strip()[:500]
    updated = Curiosity.objects.filter(pk=pk).update(question=question)
    if not updated:
        return httpkit.err("条目不存在", 404)
    return httpkit.ok("已保存" if question else "问题已清空", id=pk, question=question)


@require_POST
def reopen(request, pk):
    """把「已消化」放回待深读（误点/想再想想的退路）。"""
    updated = Curiosity.objects.filter(pk=pk).update(state="open", done_at=None)
    if not updated:
        return httpkit.err("条目不存在", 404)
    return httpkit.ok("已放回待深读", id=pk)


@require_POST
def done(request, pk):
    """清单页「已消化」。"""
    if not signals.mark_done(pk):
        return httpkit.err("条目不存在", 404)
    return httpkit.ok("已消化", id=pk)
