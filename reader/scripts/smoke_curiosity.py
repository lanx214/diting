"""端到端冒烟：真正打 HTTP，验证 ? / ✓ / ⊘ / ☆ / 已消化 五个动作。

用法：python scripts/smoke_curiosity.py

★ 会真的改 miniflux 状态 —— 但每条都自己还原：测试条目会被重新标回未读、
   星标会被取消、本地 Curiosity / FeedSignal 行会被删掉。跑完不应该留下痕迹。
   如果中途崩了，看清打印的 entry id，手动还原（或直接等下次 refresh）。

为什么需要它：`verify_curiosity.py` 只查模板/路由/过滤，证明不了
「点 ? 之后那篇文章在 miniflux 里真的变已读」——那是两个系统之间的一致性，
只能拿真条目试。
"""
import json
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
sys.path.insert(0, os.path.join(BASE, "apps"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django  # noqa: E402

django.setup()

import requests  # noqa: E402

from core.datasource import get_datasource  # noqa: E402
from core.models import Curiosity, FeedSignal  # noqa: E402

HOST = "http://127.0.0.1:8099"
ok = bad = 0
fails = []
touched = []          # 需要还原成未读的 entry id
starred_back = []     # 需要取消星标的 entry id


def yes(cond, msg, detail=""):
    global ok, bad
    if cond:
        ok += 1
        print(f"  ok  {msg}")
    else:
        bad += 1
        fails.append(msg)
        print(f"  BAD {msg}" + (f"  —— {detail}" if detail else ""))


s = requests.Session()
s.trust_env = False           # ★ 系统代理会把 localhost 劫走
s.proxies = {}
r = s.get(f"{HOST}/", timeout=90)
token = s.cookies.get("csrftoken")
H = {"X-CSRFToken": token, "Referer": HOST + "/"}
yes(r.status_code == 200 and bool(token), "首页 200 且拿到 csrftoken",
    f"status={r.status_code} token={bool(token)}")

ds = get_datasource()
unread = []
for e in ds.iter_unread():
    unread.append(e)
    if len(unread) >= 3:
        break
yes(len(unread) >= 3, "拿到至少 3 条未读条目", f"只有 {len(unread)} 条")
if len(unread) < 3:
    print("!! 未读不足，无法冒烟；请先 refresh 抓点新文章")
    sys.exit(1)

e_ask, e_read, e_nope = unread[0], unread[1], unread[2]
print(f"  试样：ask={e_ask.id} read={e_read.id} nope={e_nope.id}")

try:
    print("1. `?` 好奇：存问题 + 标已读 + 记 curious 信号")
    touched.append(e_ask.id)
    r = s.post(f"{HOST}/curiosity/ask/{e_ask.id}", data={"question": "-冒烟问题"},
               headers=H, timeout=90)
    js = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    yes(r.status_code == 200 and js.get("ok"), "ask 返回 ok", f"{r.status_code} {r.text[:160]}")
    after = ds.get_entry(e_ask.id)
    yes(after is not None and after.status == "read", "miniflux 里边条已变已读",
        f"status={getattr(after, 'status', None)}")
    cur = Curiosity.objects.filter(entry_id=e_ask.id).first()
    yes(cur is not None and cur.question == "-冒烟问题", "Curiosity 落库且问题存下",
        str(cur and cur.question))
    yes(FeedSignal.objects.filter(entry_id=e_ask.id, action="curious").exists(),
        "记了 curious 信号")
    page = s.get(f"{HOST}/curiosity/?state=open", timeout=90).text
    yes("-冒烟问题" in page, "清单页能看见这条问题")

    print("2. `✓` 已读：只标已读 + read 信号（不进画像）")
    touched.append(e_read.id)
    r = s.post(f"{HOST}/curiosity/read/{e_read.id}", headers=H, timeout=90)
    yes(r.status_code == 200 and r.json().get("ok"), "read 返回 ok", r.text[:160])
    yes(ds.get_entry(e_read.id).status == "read", "miniflux 已读")
    yes(FeedSignal.objects.filter(entry_id=e_read.id, action="read").exists(), "记了 read 信号")
    yes(not Curiosity.objects.filter(entry_id=e_read.id).exists(), "✓ 不会进好奇清单")

    print("3. `✓` 翻面：已读行再点一次退回未读（Miniflux 手感，2026-11-27）")
    r = s.post(f"{HOST}/curiosity/toggle/{e_read.id}", headers=H, timeout=90)
    body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    yes(r.status_code == 200 and body.get("ok"), "toggle 返回 ok", r.text[:160])
    yes(body.get("unread") is True, "toggle 返回 unread=True", str(body))
    yes(ds.get_entry(e_read.id).status == "unread", "miniflux 退回未读")
    r = s.post(f"{HOST}/curiosity/toggle/{e_read.id}", headers=H, timeout=90)
    body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    yes(body.get("unread") is False, "再 toggle 回已读", str(body))
    yes(ds.get_entry(e_read.id).status == "read", "miniflux 又变已读")
    yes(FeedSignal.objects.filter(entry_id=e_read.id, action="read").count() == 2,
        "两次标已读各记一条 read 信号（退回未读不记）",
        str(FeedSignal.objects.filter(entry_id=e_read.id, action="read").count()))

    print("4. `⊘` 不感兴趣：标已读 + not_interested 信号（不进画像）")
    touched.append(e_nope.id)
    r = s.post(f"{HOST}/curiosity/nope/{e_nope.id}", headers=H, timeout=90)
    yes(r.status_code == 200 and r.json().get("ok"), "nope 返回 ok", r.text[:160])
    yes(ds.get_entry(e_nope.id).status == "read", "miniflux 已读")
    yes(FeedSignal.objects.filter(entry_id=e_nope.id, action="not_interested").exists(),
        "记了 not_interested 信号")

    print("5. 清单页「已消化」")
    pk = Curiosity.objects.get(entry_id=e_ask.id).pk
    r = s.post(f"{HOST}/curiosity/done/{pk}", headers=H, timeout=90)
    yes(r.status_code == 200 and r.json().get("ok"), "done 返回 ok", r.text[:160])
    yes(Curiosity.objects.get(pk=pk).state == "done", "状态变 done")
    yes(Curiosity.objects.get(pk=pk).done_at is not None, "done_at 落了时间")

    print("6. ☆ 星标：额外记一条 star 信号")
    star_entry = None
    for e in ds.list_entries(status="all", limit=40):
        if not e.starred:
            star_entry = e
            break
    if star_entry is None:
        yes(False, "找到一条未星标条目用于测试")
    else:
        starred_back.append(star_entry.id)
        r = s.post(f"{HOST}/hx/star/{star_entry.id}", headers=H, timeout=90)
        yes(r.status_code == 200, "hx/star 返回 200", str(r.status_code))
        yes(FeedSignal.objects.filter(entry_id=star_entry.id, action="star").exists(),
            "记了 star 信号")
        print(f"  （未星标试样 entry={star_entry.id}）")

finally:
    print("7. 还原")
    if touched:
        n = ds.mark_unread(touched)
        yes(n >= 0, f"把 {len(touched)} 条试样标回未读（miniflux 返回 {n}）")
    for eid in starred_back:
        try:
            ds.toggle_star(eid, False)
        except Exception as exc:                     # noqa: BLE001
            print(f"  !! 取消星标失败 entry={eid}: {exc}")
    Curiosity.objects.filter(entry_id__in=touched).delete()
    FeedSignal.objects.filter(entry_id__in=touched).delete()
    if starred_back:
        FeedSignal.objects.filter(entry_id__in=starred_back, action="star").delete()
    left_c = Curiosity.objects.filter(entry_id__in=touched).count()
    left_s = FeedSignal.objects.filter(entry_id__in=touched + starred_back).count()
    yes(left_c == 0 and left_s == 0, "本地测试行已清空", f"curiosity={left_c} signal={left_s}")

print()
print(f"ok={ok} bad={bad}")
if bad:
    print("失败项：")
    for f in fails:
        print("  -", f)
sys.exit(1 if bad else 0)
