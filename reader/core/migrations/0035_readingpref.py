# 用户 2026-12-10 需求 3：阅读默认合并为**单一模式**，并支持分类级。
#
# 旧表 FeedReadingPref(feed_id, layout, reading_mode)：两个独立三态，
# 能拼出「杂志 + 手风琴」这种没人要的组合，而且一个源要设两次。
# 新表 ReadingPref(kind, target_id, mode)：一对绑死 —— list = 列表+手风琴、
# mag = 杂志+覆盖；`kind` 把「单个源」和「整个分类」放进同一张表。
#
# 旧数据映射（只搬能落成一对的行）：
#   reading_mode=accordion 或 layout=list → list
#   reading_mode=overlay   或 layout=mag  → mag
#   两列都空（纯「跟随全局」）→ 不搬，正好等价于新表的「没有这一行」。
import django.db.models.deletion
from django.db import migrations, models


def _mode_of(layout, reading_mode):
    if reading_mode == "accordion" or layout == "list":
        return "list"
    if reading_mode == "overlay" or layout == "mag":
        return "mag"
    return ""


def forwards(apps, schema_editor):
    Old = apps.get_model("core", "FeedReadingPref")
    New = apps.get_model("core", "ReadingPref")
    for row in Old.objects.all().iterator():
        mode = _mode_of(row.layout, row.reading_mode)
        if not mode:
            continue
        New.objects.update_or_create(
            kind="feed", target_id=row.feed_id, defaults={"mode": mode})


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0034_feedreadingpref"),
    ]

    operations = [
        migrations.CreateModel(
            name="ReadingPref",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True,
                                           serialize=False, verbose_name="ID")),
                ("kind", models.CharField(
                    choices=[("feed", "单个源"), ("cat", "整个分类")], max_length=8)),
                ("target_id", models.IntegerField()),
                ("mode", models.CharField(blank=True, default="", max_length=8)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "unique_together": {("kind", "target_id")},
            },
        ),
        migrations.RunPython(forwards, migrations.RunPython.noop),
        migrations.DeleteModel(name="FeedReadingPref"),
    ]
