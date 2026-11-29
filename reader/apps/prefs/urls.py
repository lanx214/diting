from django.urls import path

from . import views

urlpatterns = [
    path("prefs", views.index, name="prefs_index"),
    path("prefs/save", views.save, name="prefs_save"),
    path("prefs/reset", views.reset, name="prefs_reset"),
    # 全局层文件（画像 / 本体）：整篇 markdown，不是键值，单独端点
    path("prefs/file", views.save_file, name="prefs_file"),
    # AI 作用域：按源开关（模型调用是有成本的，默认全关）
    path("prefs/ai", views.ai_toggle, name="prefs_ai"),
    # 画像提案：机器提议、人工采纳（采纳前自动备份旧画像）
    path("prefs/proposals/generate", views.proposals_generate, name="prefs_proposals_generate"),
    path("prefs/proposals/<int:pk>/<str:act>", views.proposal_act, name="prefs_proposal_act"),
]
