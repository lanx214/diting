# Merge upstream 0032_annotation_kind（全文笔记 digest，2026-12-25）with
# fork leaf 0035_readingpref（阅读模式合并）into a single migration graph.
# No schema change of its own; the column/constraint come from 0032_annotation_kind.

from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0035_readingpref"),
        ("core", "0032_annotation_kind"),
    ]

    operations = []
