from django.urls import path

from . import views

urlpatterns = [
    path("translate/feed", views.set_feed, name="translate_feed"),
    path("translate/entry", views.retranslate, name="translate_entry"),
    path("translate/status", views.status, name="translate_status"),
    # ★ 正文翻译（逐片对照）：POST 触发（后台线程）、GET 查单篇进度
    path("translate/body", views.body_translate, name="translate_body"),
    path("translate/body/status", views.body_status, name="translate_body_status"),
    path("translate/body/pairs", views.body_pairs, name="translate_body_pairs"),
    path("translate/body/partial", views.body_partial, name="translate_body_partial"),
    path("translate/body/cancel", views.body_cancel, name="translate_body_cancel"),
]
