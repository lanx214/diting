"""批量调级 + 手工调级入信号流 的只读验证。

用法：python scripts/verify_batch_level.py
（不写库、不改数据；真实提交请见 scripts/smoke_curiosity.py 或手工点界面）

钉住的风险：
1) 行内勾选框被删掉或漏掉 data-entry → 批量条拿不到条目 id，点了没反应
2) app.js 的委派被删 → 勾选后底部不出现批量条
3) .sel-bar / .row-sel 样式丢失 → 勾选框在窄屏挤压标题
4) /triage/level 允许 GET → 被预取或爬虫误触发批量调级
5) "调级" 动作被误加入 PROFILE_ACTIONS → 手工纠错污染兴趣画像
"""
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
sys.path.insert(0, os.path.join(BASE, "apps"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django  # noqa: E402

django.setup()

from django.test import Client  # noqa: E402

from core.models import PROFILE_ACTIONS, SIGNAL_ACTIONS  # noqa: E402

ok = 0
bad = 0


def good(msg):
    global ok
    ok += 1
    print("ok  -", msg)


def no(msg):
    global bad
    bad += 1
    print("BAD -", msg)


def read(path):
    with open(os.path.join(BASE, path), encoding="utf-8") as fh:
        return fh.read()


# ---- 1) 行内勾选框 ----
row = read("templates/reader/_row.html")
if 'class="row-sel"' in row:
    good("_row.html 有 .row-sel 勾选框")
else:
    no("_row.html 缺 .row-sel 勾选框")

if re.search(r'class="row-sel"[^>]*data-entry="\{\{ row\.entry\.id \}\}"', row) or re.search(
    r'data-entry="\{\{ row\.entry\.id \}\}"[^>]*class="row-sel"', row
):
    good("勾选框带 data-entry（批量条能取到条目 id）")
else:
    no("勾选框缺 data-entry")

# ---- 2) app.js 行为 ----
js = read("static/app.js")
for name in ("ensureSelBar", "updateSelBar", "selIds", "prefsAiToggle"):
    if name in js:
        good("app.js 有 %s" % name)
    else:
        no("app.js 缺 %s" % name)

if '/triage/level' in js:
    good("app.js 提交到 /triage/level")
else:
    no("app.js 未提交到 /triage/level")

if "批量调级" in js:
    good("批量调级带上 note")
else:
    no("批量调级缺 note")

# ---- 3) 样式 ----
css = read("static/app.css")
for sel in (".row-sel", ".sel-bar"):
    if sel in css:
        good("app.css 有 %s" % sel)
    else:
        no("app.css 缺 %s" % sel)

# ---- 4) 端点只接受 POST ----
c = Client(SERVER_NAME="127.0.0.1")
r = c.get("/triage/level")
if r.status_code == 405:
    good("GET /triage/level → 405")
else:
    no("GET /triage/level 返回 %s（应为 405）" % r.status_code)

# ---- 5) 调级不进画像 ----
if "level" not in PROFILE_ACTIONS:
    good("PROFILE_ACTIONS 不含 level（调级不喂画像）")
else:
    no("PROFILE_ACTIONS 含 level（会污染画像）")

if any(k == "level" for k, _ in SIGNAL_ACTIONS):
    good("SIGNAL_ACTIONS 含 level")
else:
    no("SIGNAL_ACTIONS 缺 level")

print("\nok=%d bad=%d" % (ok, bad))
sys.exit(1 if bad else 0)
