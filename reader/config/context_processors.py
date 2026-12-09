"""全局模板上下文（asset_v 等）。"""
from pathlib import Path

from django.conf import settings


def asset_version(request):
    """静态资源版本号：取 app.css / app.js 的最新 mtime（秒）。

    diting 本地是 dev static，没有 ManifestStaticFiles 的哈希文件名；改完前端
    浏览器常按旧缓存复用，得让人手动 Ctrl+F5。把 mtime 拼进静态 URL 的查询串，
    改完刷新一次页面就生效（2026-12-09，卡片视图改版时踩到）。
    """
    static_dir = Path(settings.BASE_DIR) / "static"
    latest = 0
    for name in ("app.css", "app.js"):
        try:
            latest = max(latest, int((static_dir / name).stat().st_mtime))
        except OSError:
            continue
    return {"asset_v": str(latest)}
