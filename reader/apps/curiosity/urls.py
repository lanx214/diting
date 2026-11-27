"""好奇清单页与阅读页三个动作端点的路由（2026-11-27）。

★ 三个动作端点都在 `/curiosity/` 下（而不是 `reader/urls.py`）：
  它们的写入目标是本地表 + 画像信号，和「阅读页」的渲染逻辑没有关系；
  放在这里，将来删/改阅读页不会连带打断动作端点。
★ 都吃 POST 且返回 JSON —— 与 `app.js::postForm` 的既有契约一致。
"""
from django.urls import path

from . import views

app_name = "curiosity"

urlpatterns = [
    path("curiosity/", views.index, name="curiosity_index"),
    # 阅读页 `?`：存问题 + 标已读 + 记 curious 信号
    path("curiosity/ask/<int:entry_id>", views.ask, name="curiosity_ask"),
    # 阅读页 `✓`：只标已读 + 记 read 信号（中性动作）
    path("curiosity/read/<int:entry_id>", views.mark_read, name="curiosity_read"),
    # 阅读页 `✓` 的翻面：已读行再点一次退回未读（对齐 Miniflux 手感）
    path("curiosity/toggle/<int:entry_id>", views.toggle, name="curiosity_toggle"),
    # 阅读页 `⊘`：标已读 + 记 not_interested 信号（不进画像）
    path("curiosity/nope/<int:entry_id>", views.not_interested,
         name="curiosity_nope"),
    # 清单页「已消化」
    path("curiosity/done/<int:pk>", views.done, name="curiosity_done"),
    # 清单页就地补/改问题（无 AI 部分）
    path("curiosity/question/<int:pk>", views.set_question,
         name="curiosity_question"),
    # 清单页「放回待深读」（撤销已消化）
    path("curiosity/reopen/<int:pk>", views.reopen, name="curiosity_reopen"),
]
