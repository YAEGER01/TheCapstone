# caufa_portal/urls.py
from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from django.contrib.auth import views as auth_views
from core_system.auth_views import change_password, forgot_password, officer_login, reset_password

from django.views.generic import RedirectView

from django.contrib.staticfiles.urls import staticfiles_urlpatterns

from core_system.public_views import (
    about_page, officers_page, activities_page,
    gallery_page, resources_page, announcements_page, news_page, news_detail,
    announcement_detail,
)

def sw_js(request):
    # Read bytes + HttpResponse (not FileResponse(open(...))) so the ASGI
    # handler serves it without the "StreamingHttpResponse must consume
    # synchronous iterators" warning, and the file handle is never leaked.
    sw_path = settings.BASE_DIR / "static" / "sw.js"
    try:
        content = sw_path.read_bytes()
    except FileNotFoundError:
        from django.http import Http404
        raise Http404("sw.js not found")
    from django.http import HttpResponse
    response = HttpResponse(content, content_type="application/javascript")
    # Dev: always revalidate so a stale service worker never masks edits.
    response["Cache-Control"] = "no-cache"
    return response


def health_check(request):
    from django.http import JsonResponse
    return JsonResponse({"ok": True, "status": "healthy"})


def openai_models_compat(request):
    """Quietly handle model-discovery probes from LAN AI tooling.

    CAUFA is not an inference server, so it intentionally advertises no
    models. Returning the standard empty OpenAI-compatible list prevents a
    misconfigured local client from turning harmless probes into 404 noise.
    """
    from django.http import JsonResponse
    return JsonResponse({"object": "list", "data": []})

urlpatterns = [
    path("favicon.ico", RedirectView.as_view(url="/static/img/isu_caufa_official.png", permanent=True)),
    path("sw.js", sw_js),
    path("health", health_check, name="health_check"),
    path("v1/models", openai_models_compat, name="openai_models_compat"),
    path("v1/models/", openai_models_compat),
    path("admin/", admin.site.urls),
    # Login is the public entry point. The landing/homepage is intentionally
    # not routed: opening the site root sends visitors straight to the login
    # portal (the homepage views/templates are kept only as a code backup).
    path("", RedirectView.as_view(pattern_name="login", permanent=False), name="home"),
    # Page routes
    path("about/", about_page, name="about_page"),
    path("officers/", officers_page, name="officers_page"),
    path("activities/", activities_page, name="activities_page"),
    path("gallery/", gallery_page, name="gallery_page"),
    path("news/", news_page, name="news_page"),
    path("news/<slug:slug>/", news_detail, name="news_detail"),
    path("resources/", resources_page, name="resources_page"),
    path("announcements/", announcements_page, name="announcements_page"),
    path("announcements/<int:announcement_id>/", announcement_detail, name="announcement_detail"),
    # 2. Login Portal: Moved to http://127.0.0.1:8000/login/
    path(
        "login/",
        officer_login,
        name="login",
    ),
    path("forgot-password/", forgot_password, name="forgot_password"),
    path("reset-password/", reset_password, name="reset_password"),
    path("change-password/", change_password, name="change_password"),
    # Treasurer workspace + internal module fragments
    path("", include("core_system.urls")),
]

# Serve uploaded media and static files during development
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
    urlpatterns += staticfiles_urlpatterns()
    urlpatterns += [path("__reload__/", include("django_browser_reload.urls"))]
else:
    # Uploaded files (e.g. member profile photos) must remain reachable in
    # production, where no separate static-file server is configured.
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
    # Shared cPanel (no SSH, no static-dir mapping, no nginx): serve the
    # collected static files straight from Django when CPANEL_MODE=True
    # (run `collectstatic` on your home PC, upload `staticfiles/`).
    # Local dev and VPS keep using runserver/nginx and skip this.
    if getattr(settings, "CPANEL_MODE", False):
        urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)

handler403 = "core_system.president_views.permission_denied_view"
handler404 = "core_system.url_obfuscation_views.obfuscated_not_found_view"
