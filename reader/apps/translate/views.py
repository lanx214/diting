"""标题翻译的写操作与状态接口。

★ 只碰本地数据：开关写 `FeedTranslation`，译文写 `EntryTranslation`，
  **不写 Miniflux**（标题原文永远是 Miniflux 的真相）。
★ 响应约定与 `app.js::postForm` 一致：`{ok, detail}` / `{ok:false, error}`。
"""
import logging

from django.http import JsonResponse
from django.views.decorators.http import require_GET, require_POST

from core.datasource import get_datasource

from core import bodytranslate, translate

log = logging.getLogger(__name__)


def _int_arg(request, *names):
    for name in names:
        raw = (request.POST.get(name) or request.GET.get(name) or "").strip()
        if raw:
            try:
                return int(raw)
            except ValueError:
                return None
    return None


@require_POST
def set_feed(request):
    """开启 / 关闭某个 feed 的标题翻译。"""
    feed_id = _int_arg(request, "feed", "feed_id")
    if not feed_id:
        return JsonResponse({"ok": False, "error": "feed 非法"}, status=400)
    action = (request.POST.get("action") or "").strip().lower()
    if action not in ("on", "off"):
        return JsonResponse({"ok": False, "error": "action 必须是 on / off"}, status=400)
    try:
        res = translate.set_enabled(feed_id, action == "on")
    except Exception as exc:  # noqa: BLE001  写开关失败要给前端原话，不能 500
        log.warning("标题翻译开关失败 feed=%s：%s", feed_id, exc)
        return JsonResponse({"ok": False, "error": f"保存失败：{exc}"}, status=500)
    if not res.get("ok"):
        return JsonResponse(res, status=400)
    return JsonResponse(res)


@require_POST
def retranslate(request):
    """文章右键：翻译 / 重新翻译单条标题。"""
    entry_id = _int_arg(request, "entry_id", "entry")
    if not entry_id:
        return JsonResponse({"ok": False, "error": "entry_id 非法"}, status=400)
    try:
        res = translate.retranslate_entry(entry_id)
    except Exception as exc:  # noqa: BLE001
        log.warning("标题重译失败 entry=%s：%s", entry_id, exc)
        return JsonResponse({"ok": False, "error": f"翻译失败：{exc}"}, status=500)
    return JsonResponse(res, status=200 if res.get("ok") else 400)


@require_GET
def status(request):
    """前端轮询：任务状态 + 翻译池余量。"""
    return JsonResponse(translate.status())


# ------------------------------------------------------------------ 正文翻译
@require_POST
def body_translate(request):
    """触发单篇正文翻译（逐段对照）。后台线程跑，前端轮询 body/status。

    ★ 幂等由 core.bodytranslate.trigger 负责：缓存命中直接返回 cached，
      failed 退避期内拒绝；成功后缓存固化。
    ★ force=1 是「重译」：丢弃已有译文从头翻。改 prompt 不再自动让旧译文失效
      （见 bodytranslate.CACHE_MIN_VERSION），想换译文只能走这条显式路径。
      有「译文上」的划线/批注时先回 need_confirm + msg，人点确认才带
      confirm=1 重发 —— 与「抓取全文」「重跑日报」同一契约，后端权威：
      前端拦不住的改包请求不该被当成授权。
    """
    entry_id = _int_arg(request, "entry_id", "entry")
    if not entry_id:
        return JsonResponse({"ok": False, "error": "entry_id 非法"}, status=400)
    force = request.POST.get("force") == "1"
    if force and request.POST.get("confirm") != "1":
        try:
            from core import marks
            warn = marks.retranslate_warning("entry", str(entry_id))
        except Exception as exc:  # noqa: BLE001  确认材料算不出来不该 500
            log.warning("重译确认材料失败 entry=%s：%s", entry_id, exc)
            warn = {"total": 0, "msg": ""}
        if warn.get("total"):
            return JsonResponse({
                "ok": False, "need_confirm": True, "msg": warn["msg"],
                "trans_marks": warn["total"],
                # 老前端把 ok=false 当 error toast，给人话别留"未知原因"
                "error": "重译会覆盖现有译文，需要确认",
            })
    try:
        res = (bodytranslate.retranslate(int(entry_id)) if force
               else bodytranslate.trigger(int(entry_id)))
    except Exception as exc:  # noqa: BLE001
        log.warning("正文翻译触发失败 entry=%s：%s", entry_id, exc)
        return JsonResponse({"ok": False, "error": f"翻译失败：{exc}"}, status=500)
    return JsonResponse(res, status=200 if res.get("ok") else 400)


@require_GET
def body_status(request):
    """前端轮询：单篇正文翻译进度。"""
    entry_id = _int_arg(request, "entry_id", "entry")
    if not entry_id:
        return JsonResponse({"ok": False, "error": "entry_id 非法"}, status=400)
    return JsonResponse(bodytranslate.status(int(entry_id)))


@require_POST
def body_cancel(request):
    """用户主动取消翻译：置 cancel 标志，后台在段/批边界优雅退出。

    ★ 已完成的段保留（partial），下次点翻译直接续翻剩余段（断点续翻）。
    """
    entry_id = _int_arg(request, "entry_id", "entry")
    if not entry_id:
        return JsonResponse({"ok": False, "error": "entry_id 非法"}, status=400)
    return JsonResponse(bodytranslate.cancel_entry(int(entry_id)))


@require_GET
def body_pairs(request):
    """翻译完成后前端取逐片对照数据（只在 done 后调一次，非轮询）。

    ★ 原文片现从 Miniflux 取（拿 content 算切分），译文从缓存读；
      两者切法一致才能按片对齐。返回 JSON，前端用 textContent 渲染防 XSS。
    """
    entry_id = _int_arg(request, "entry_id", "entry")
    if not entry_id:
        return JsonResponse({"ok": False, "error": "entry_id 非法"}, status=400)
    try:
        entry = get_datasource().get_entry(int(entry_id))
        content = (entry.content or "") if entry else ""
    except Exception as exc:  # noqa: BLE001
        return JsonResponse({"ok": False, "error": f"取条目失败：{exc}"}, status=400)
    pairs = bodytranslate.pairs_for_entry(int(entry_id), content)
    return JsonResponse({"ok": True, "pairs": pairs, "count": len(pairs)})


@require_GET
def body_partial(request):
    """翻译中前端轮询到的「已翻完部分」：返回已穿插译文后的正文 HTML。

    ★ 增量展示：后台每翻完一片就把部分结果落库（status=partial），这里按同样的
      interleave_into_html 现算（定位只有一份），前端用返回的 html 替换 .detail-content
      的 innerHTML，翻一段展示一段。返回的 html 可能为空（还没翻完任何一片）。
    ★ 与详情页正文同口径：先 annotate_html 回填划线 <mark>，再 interleave 插译文，
      否则就地替换正文会把已有高亮洗掉。
    """
    entry_id = _int_arg(request, "entry_id", "entry")
    if not entry_id:
        return JsonResponse({"ok": False, "error": "entry_id 非法"}, status=400)
    try:
        entry = get_datasource().get_entry(int(entry_id))
        content = (entry.content or "") if entry else ""
    except Exception as exc:  # noqa: BLE001
        return JsonResponse({"ok": False, "error": f"取条目失败：{exc}"}, status=400)
    # 回填划线高亮（与详情页同口径），失败不拖垮正文
    try:
        from core import marks
        marks_data = marks.list_marks("entry", str(entry_id))
        html = marks.annotate_html(content, marks_data, None)
    except Exception as exc:  # noqa: BLE001
        log.warning("正文翻译增量：划线回填失败 entry=%s：%s", entry_id, exc)
        html = content
    # 穿插已翻完的译文
    html = bodytranslate.interleave_into_html(html, int(entry_id), content,
                                               enabled=True)
    return JsonResponse({"ok": True, "html": html})
