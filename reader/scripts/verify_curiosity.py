"""验证「好奇清单 + 每行四动作 + 信号表」（阶段 0，不需要任何 AI）。

用法：python scripts/verify_curiosity.py

背景（2026-11-27，用户 m00918 定稿）：每行除了 ☆ 再给 ? ✓ ⊘ 三个动作。
  ?  = 领域外但感兴趣 —— 存下我的问题，**同时**把文章标已读，进「好奇清单」页；
  ✓  = 中性已读，不入画像；
  ⊘  = 不感兴趣，只记源级信号，**不进画像**。

核心风险，本脚本逐个钉住：

  A. **端点必须是 POST-only**：`/curiosity/` 是只读清单，但 ask/read/nope/done
     会改 miniflux 状态和本地表。少了 `@require_POST`，浏览器预取、链接预览、
     爬虫 GET 一下就把未读吃了。
  B. **⊘ 误入画像**：`PROFILE_ACTIONS = ("curious", "star")`。哪天有人为了
     「顺手统计」把 read/not_interested 加进去，一次手滑点 ⊘ 就会被当成读者偏好
     写进画像 —— 这正是 2026-10-15 那次分层失效的同类事故（见
     scripts/verify_prompt_layering.py 头部）。
  C. **✓/⊘ 只在未读行出现**：读过的行还挂着 ✓，点了只是空转、还会弹
     「已处理」，用户会以为坏了。
  D. **入口丢失**：rail 里没有「好奇」，清单页就是孤岛（旧实现就是这么丢的）。

覆盖：
  1. `/curiosity/` 页面 200，含表格头与空态/筛选 chip
  2. 四个写端点拒绝 GET（405），且 URL 反查正确
  3. `PROFILE_ACTIONS` 恰为 curious/star；`profile_signals()` 真能过滤掉 read/⊘
  4. `_row.html` 三个按钮的可见性判断 + `base.html` 的 rail 入口
  5. 模板与 JS 的钩子对得上（data-act / curiosityDialog / postForm）
"""
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
sys.path.insert(0, os.path.join(BASE, "apps"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django  # noqa: E402

django.setup()

from django.test import Client  # noqa: E402
from django.urls import reverse  # noqa: E402
from django.utils import timezone  # noqa: E402

from core import signals as si  # noqa: E402
from core.models import PROFILE_ACTIONS, FeedSignal  # noqa: E402

ok = bad = 0
fails = []


def yes(cond, msg, detail=""):
    global ok, bad
    if cond:
        ok += 1
        print(f"  ok  {msg}")
    else:
        bad += 1
        fails.append(msg)
        print(f"  BAD {msg}" + (f"  —— {detail}" if detail else ""))


def read(rel):
    with open(os.path.join(BASE, rel), encoding="utf-8") as fh:
        return fh.read()


print("1. /curiosity/ 页面")
c = Client(raise_request_exception=False, SERVER_NAME="127.0.0.1")
r = c.get("/curiosity/")
yes(r.status_code == 200, "/curiosity/ 返回 200", f"实际 {r.status_code}")
html = r.content.decode("utf-8", "replace")
yes("好奇清单" in html, "页面标题含「好奇清单」")
yes("待深读" in html, "默认筛选「待深读」在")
yes("全部" in html, "筛选 chip 有「全部」")
for frag in ("/static/app.js", "/static/app.css"):
    yes(frag in html, f"页面引用了 {frag}")

# 清单是空的（或全是 done）时表格不渲染 —— 塞两条临时行，把「有行」的分支也走一遍。
from core.models import Curiosity  # noqa: E402

try:
    Curiosity.objects.create(entry_id=-9991, feed_id=-1, feed_title="verify源",
                             title="好奇行-待深读", url="https://example.invalid/a",
                             question="-检测问题内容")
    Curiosity.objects.create(entry_id=-9992, feed_id=-1, feed_title="verify源",
                             title="好奇行-已消化", url="", question="",
                             state="done")
    all_html = c.get("/curiosity/?state=all").content.decode("utf-8", "replace")
    for label in ("我的问题", "记录于", "来源", "文章", "动作"):
        yes(label in all_html, f"表格头含「{label}」")
    yes("-检测问题内容" in all_html, "问题正文渲染出来了")
    yes("好奇行-待深读" in all_html, "文章标题渲染出来了")
    yes('class="btn btn-done"' in all_html, "待深读行有「已消化」按钮")
    yes("没有被消化" in all_html or "已消化</span>" in all_html, "已消化的行显示状态而非按钮")
    yes("/?open=-9991" in all_html, "标题链到阅读页 `/?open=`")
finally:
    Curiosity.objects.filter(entry_id__in=(-9991, -9992)).delete()

print("2. 写端点只吃 POST")
for name, url in (
    ("ask", reverse("curiosity:curiosity_ask", args=[1])),
    ("read", reverse("curiosity:curiosity_read", args=[1])),
    ("toggle", reverse("curiosity:curiosity_toggle", args=[1])),
    ("question", reverse("curiosity:curiosity_question", args=[1])),
    ("reopen", reverse("curiosity:curiosity_reopen", args=[1])),
    ("nope", reverse("curiosity:curiosity_nope", args=[1])),
    ("done", reverse("curiosity:curiosity_done", args=[1])),
):
    rr = c.get(url)
    yes(rr.status_code == 405, f"/curiosity/{name}/ 拒绝 GET", f"实际 {rr.status_code}")
    yes(url.startswith("/curiosity/"), f"{name} 路由落在 /curiosity/ 前缀", url)

print("3. 画像信号只取 curious + star")
yes(tuple(PROFILE_ACTIONS) == ("curious", "star"), "PROFILE_ACTIONS 恰为 (curious, star)", str(PROFILE_ACTIONS))
for bad_act in ("read", "not_interested"):
    yes(bad_act not in PROFILE_ACTIONS, f"{bad_act} 不在画像输入里")

made = []
try:
    for act in ("curious", "star", "read", "not_interested"):
        made.append(FeedSignal(entry_id=-1, feed_id=-1, action=act, note="verify_curiosity",
                               source="verify", ts=timezone.now()))
    FeedSignal.objects.bulk_create(made)
    qs = FeedSignal.objects.filter(entry_id=-1)
    got = sorted(si.profile_signals(qs).values_list("action", flat=True))
    yes(got == ["curious", "star"], "profile_signals() 只留 curious/star", str(got))
finally:
    FeedSignal.objects.filter(entry_id=-1).delete()

print("4. 每行三动作的可见性")
row = read("templates/reader/_row.html")
yes('data-act="curious"' in row, "? 好奇按钮在行内")
yes('data-act="read"' in row, "✓ 已读按钮在行内")
yes('data-act="nope"' in row, "⊘ 不感兴趣按钮在行内")
yes("row.entry.unread" in row, "✓/⊘ 受 unread 判断约束")
yes(row.count("data-entry=") >= 3, "三个按钮都带 data-entry")
# 2026-11-27：已读行必须还能点 ✓ 退回未读（Miniflux 手感）
yes("{% if not row.entry.unread %}on{% endif %}" in row, "已读行的 ✓ 带 on 态（可点回未读）")
yes('title="{% if row.entry.unread %}标记为已读{% else %}标记为未读{% endif %}"' in row,
    "✓ 的 title 随状态切换")

print("5. 左栏入口与前端钩子")
base = read("templates/base.html")
yes('href="/curiosity/"' in base, "base.html 有「好奇」入口")
yes("好奇" in base, "入口文字是「好奇」")
js = read("static/app.js")
yes("function curiosityDialog" in js, "app.js 有 curiosityDialog")
yes('postForm("/curiosity/ask/"' in js, "浮层提交走 postForm(/curiosity/ask/)")
yes('class="act-btn"' in js or "act-btn" in js, "app.js 绑了 .act-btn 点击")
# 已读 ↔ 未读翻转（2026-11-27）：端点 + 就地改行 + 只刷左栏计数
yes("/curiosity/toggle/" in js, "✓ 走 /curiosity/toggle/ 翻转")
yes("function applyReadState" in js, "app.js 有 applyReadState（就地改行）")
yes("function refreshTreeCounts" in js, "app.js 只刷 #tree 计数，不重拉列表")
css = read("static/app.css")
yes(".act-btn" in css, "app.css 有 .act-btn 样式")
yes(".col-acts" in css, "app.css 有 .col-acts 容器样式")
yes(".act-btn.on" in css, "app.css 有已读态 .act-btn.on 样式")
yes(".entry-row:not(.is-unread)" in css, "app.css 让已读行整行变灰")
# 阶段 1 的无 AI 部分：就地补问题 + 撤销已消化
yes("function questionEditor" in js, "app.js 有 questionEditor（就地补问题）")
yes("/curiosity/question/" in js, "补问题走 /curiosity/question/")
yes("/curiosity/reopen/" in js, "放回走 /curiosity/reopen/")
yes(".q-input" in css, "app.css 有 .q-input 样式")
lst = read("templates/curiosity/list.html")
yes('class="btn btn-q"' in lst, "清单页有 ✎ 补问题按钮")
yes("data-raw=" in lst, "清单页把原问题存在 data-raw（就地编辑用）")
yes('class="btn btn-reopen"' in lst, "已消化的行有「放回」按钮")

print()
print(f"ok={ok} bad={bad}")
if bad:
    print("失败项：")
    for f in fails:
        print("  -", f)
sys.exit(1 if bad else 0)
