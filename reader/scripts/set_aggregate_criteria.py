"""聚合类提醒（Google Scholar 提醒源）判据 + 正文上限调整。

背景（2026-11-29 用户要求）：
  · 「文献跟踪」这类源一条提醒里常列**多篇**文献（标题 + 期刊 + 摘要），
    默认 triage_char_limit=900 会把后面的文献截掉，模型只能看到第一篇；
  · 用户要求：按标题和内容判断价值，整条**取其中最高级别**，不要因为
    「只是引用增长」就一律压到 L1。

本脚本做三件事（幂等）：
  1. AppSetting.triage_char_limit = 1500（单条正文上限放大）
  2. 给 feed 19（文献跟踪）写本源判据，note 里写明「逐条判读、整条取最高级」
  3. 打印当前值与将要重判的条目数（重判由调用方决定）

用法：python scripts/set_aggregate_criteria.py
"""
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
sys.path.insert(0, os.path.join(BASE, "apps"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django  # noqa: E402

django.setup()

from core.models import AppSetting, CategoryTriageConfig, EntryRating, FeedTriageConfig  # noqa: E402

FEED_ID = 19  # 文献跟踪（Google Scholar 提醒汇总）

L0 = (
    "与消费者、电商、信息系统都无关的提醒：征稿/专刊征稿、勘误与撤稿、编委或会议通知、"
    "索引与目录页、纯技术或纯金融工程条目。"
)
L1 = (
    "提醒内文献与她的方向关系弱：纯运筹/供应链优化、纯理论建模、B2B 采纳、"
    "纯方法工具；或正文残缺、只剩标题与链接，信息不足以判断价值。"
)
L2 = (
    "提醒内文献属消费者行为但不在界面路径上（定价促销、评价口碑、平台机制、需求挖掘），"
    "或 AI 与消费者但重心不在界面（生成内容可信度、披露与信任、拟人化、算法治理、创作者侧），"
    "或可迁移到电商场景的心理学机制。"
)
L3 = (
    "提醒内文献直接研究界面与交互设计、信息呈现形式对消费者判断/偏好/选择的影响"
    "（AIGS 与生成式搜索界面、信息架构、视觉与文案形式），且带机制或边界条件的实证；"
    "或能直接改进她实验设计/识别策略的方法文章。"
)
NOTE = (
    "聚合提醒：一条提醒里常列多篇文献（标题 + 作者 + 期刊 + 摘要）。"
    "请逐条判读，整条按其中**最高**的级别给级——只要有一篇达到 L3 就给 L3，"
    "有一篇达到 L2 就至少 L2。不要因为「只是引用增长」或「提醒标题是机器生成」就一律压到 L1；"
    "只有提醒内全部文献都不相关、或正文只剩链接无法判读时，才给 L1/L0。"
)

obj, created = FeedTriageConfig.objects.update_or_create(
    feed_id=FEED_ID,
    defaults=dict(l0_text=L0, l1_text=L1, l2_text=L2, l3_text=L3, note=NOTE),
)
print(("created" if created else "updated"), "FeedTriageConfig feed_id=%d" % FEED_ID)

AppSetting.objects.update_or_create(
    key="triage_char_limit",
    defaults={"value": "1500"},
)
print("AppSetting.triage_char_limit ->", AppSetting.objects.get(key="triage_char_limit").value)

cat = CategoryTriageConfig.objects.filter(category_id=3).first()
print("分类判据(cat 3)存在:", bool(cat))

n = EntryRating.objects.filter(entry_id__in=[e for e in [4101, 4100, 4099, 4061, 4060]]).count()
print("示例条目现有评级:", n, "（重判需删除这些行，由调用方执行）")
