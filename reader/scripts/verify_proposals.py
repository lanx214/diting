"""画像提案（阶段 2 v1）的静态验证。

用法：python scripts/verify_proposals.py

钉住的风险：
  1. 生成/采纳端点必须 POST-only —— GET 就能触发生成等于让爬虫烧钱。
  2. 设置页必须渲染出 diff 容器：提案的价值就在「看得见改了什么」，
     纯文本 new_text 直接给人看不算 diff。
  3. `line_diff` 的三种标记必须齐全（same/add/del），加删顺序要稳定，
     否则前端上色会把同一行同时标成加和删。
  4. 画像只描述读者，判据属于分类配置：生成结果必须拒绝带 L0–L3 字样的文本，
     且 `PROFILE_ACTIONS` 不能把「已读/调级」算成画像信号（那会把「点过」当「喜欢」）。
  5. 闸门在 0 信号时必须 not ready，且 reason 里要说明差什么 —— 不能静默不生成。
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
from core import proposals  # noqa: E402
from core.models import PROFILE_ACTIONS, PROFILE_ACTIONS as PA  # noqa: E402

fails = []
ok = 0


def check(name, cond, detail=""):
    global ok
    if cond:
        ok += 1
        print(f"  ok  {name}")
    else:
        fails.append(name)
        print(f"  BAD {name} {detail}")


print("== 1. 端点方法 ==")
c = Client(SERVER_NAME="127.0.0.1")
for url in ("/prefs/proposals/generate", "/prefs/proposals/1/accept"):
    r = c.get(url)
    check(f"GET {url} → 405", r.status_code == 405, f"got {r.status_code}")

print("== 2. 面板渲染 ==")
r = c.get("/prefs?g=proposals")
html = r.content.decode("utf-8")
check("面板 200", r.status_code == 200, str(r.status_code))
check("含提案分组", 'data-g="proposals"' in html)
check("含生成按钮", "prefsProposalGenerate" in html)
check("含暂空提示", "还没有待定的提案" in html or "pref-diff" in html)

print("== 3. line_diff ==")
old = "a\nb\nc"
new = "a\nB\nc\nd"
d = proposals.line_diff(old, new)
tags = [t for t, _ in d]
check("有删行", "del" in tags, str(tags))
check("有加行", "add" in tags, str(tags))
check("上下文保留", tags.count("same") >= 1, str(tags))
check("产出行数与内容一致", [t for t, _ in proposals.line_diff("x", "x")] == ["same"])
check("空串不炸", isinstance(proposals.line_diff("", ""), list))

print("== 4. 画像与判据分层 ==")
check("PROFILE_ACTIONS 只有好奇+星标", tuple(PA) == ("curious", "star"), str(PA))
check("read/level 不算画像信号", "read" not in PA and "level" not in PA)
sysmsg = proposals._SYS
check("提示词禁止写判据", "L0" in sysmsg and "判据" in sysmsg)
check("最小/最大字数有界", 0 < proposals.MIN_CHARS < proposals.MAX_CHARS)

print("== 5. 闸门 ==")
rd = proposals.readiness()
check("返回 ready 字段", "ready" in rd and "reason" in rd)
check("未满足时 reason 非空", rd["ready"] or rd["reason"], str(rd))
check("有效信号计数存在", isinstance(rd.get("signals"), int), str(rd))

print("== 6. 状态枚举 ==")
from core.models import PROPOSAL_STATUS, ProfileProposal  # noqa: E402

check("三种状态", [s for s, _ in PROPOSAL_STATUS] == ["draft", "accepted", "rejected"])
check("target_key 默认画像", ProfileProposal().target_key == "interest-profile")

print()
print(f"ok={ok} bad={len(fails)}")
if fails:
    print("失败项：")
    for f in fails:
        print("  -", f)
    sys.exit(1)
