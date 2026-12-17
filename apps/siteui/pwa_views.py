"""PWA Web App Manifests, Service Worker, and dedicated OwnLobby Hub App entry.

Two distinct installable web apps share the same secure static-only service worker:
1. General OwnLobby website: ``/manifest.webmanifest`` (``id: "/"``, ``start_url: "/?source=pwa"``).
2. Dedicated OwnLobby Hub app: ``/hub-manifest-kickoff.webmanifest`` / ``/app/kickoff/``
   (``id: "/app/kickoff/"``, ``name: "OwnLobby Hub"``, ``short_name: "OL Hub"``,
    ``start_url: "/app/kickoff/launch/"``, ``scope: "/"``).

Security contract for ``/sw.js``:
- NEVER caches authenticated HTML pages, ``/app/`` routes, API endpoints, OAuth
  callbacks, tokens, CSRF endpoints, live matches/standings, or non-GET requests.
- Caches ONLY versioned public static assets under ``/static/`` and purges old
  caches automatically on every new release.
"""
from __future__ import annotations

import json
import os
import urllib.parse

from django.conf import settings
from django.http import Http404, HttpResponse
from django.shortcuts import redirect, render
from django.templatetags.static import static
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from apps.accounts import oauth

KICKOFF_APP_ALIAS = "kickoff"
KICKOFF_TOURNAMENT_SLUG = "ownlobby-efootball-cup-kickoff-edition"


def resolve_hub_app_slug(app_key: str) -> str:
    cleaned = (app_key or "").strip().lower()
    if not cleaned or cleaned == KICKOFF_APP_ALIAS:
        return KICKOFF_TOURNAMENT_SLUG
    return KICKOFF_TOURNAMENT_SLUG if cleaned == KICKOFF_TOURNAMENT_SLUG else ""


def _cache_version() -> str:
    raw = (
        os.getenv("RENDER_GIT_COMMIT", "")[:10]
        or os.getenv("STATIC_VERSION", "")
        or "ownlobby-hub-v3"
    )
    safe = "".join(ch for ch in raw if ch.isalnum() or ch in "-_.")[:24] or "v2"
    return f"ownlobby-static-v2-{safe}"


def _icon_entries() -> list[dict]:
    return [
        {
            "src": static("ownlobby/icons/icon-192.png"),
            "sizes": "192x192",
            "type": "image/png",
            "purpose": "any",
        },
        {
            "src": static("ownlobby/icons/icon-512.png"),
            "sizes": "512x512",
            "type": "image/png",
            "purpose": "any",
        },
        {
            "src": static("ownlobby/icons/icon-maskable-512.png"),
            "sizes": "512x512",
            "type": "image/png",
            "purpose": "maskable",
        },
    ]


@require_GET
def web_manifest_view(request) -> HttpResponse:
    """Serve the general OwnLobby Web App Manifest at ``/manifest.webmanifest``."""
    payload = {
        "name": "OwnLobby",
        "short_name": "OwnLobby",
        "description": "Competitive gaming tournaments, player hubs, and live match rooms.",
        "id": "/",
        "start_url": "/?source=pwa",
        "scope": "/",
        "display": "standalone",
        "orientation": "any",
        "background_color": "#0B0C0C",
        "theme_color": "#0B0C0C",
        "icons": _icon_entries(),
        "shortcuts": [
            {
                "name": "Tournaments",
                "short_name": "Events",
                "url": "/tournaments/",
                "icons": [
                    {
                        "src": static("ownlobby/icons/icon-192.png"),
                        "sizes": "192x192",
                        "type": "image/png",
                    }
                ],
            }
        ],
    }
    resp = HttpResponse(
        json.dumps(payload, indent=2),
        content_type="application/manifest+json; charset=utf-8",
    )
    resp["Cache-Control"] = "public, max-age=3600"
    return resp


@require_GET
def hub_manifest_view(request, app_key: str = KICKOFF_APP_ALIAS) -> HttpResponse:
    """Serve the dedicated OwnLobby Hub Web App Manifest with distinct app identity."""
    slug = resolve_hub_app_slug(app_key)
    if not slug:
        raise Http404
    key = KICKOFF_APP_ALIAS if slug == KICKOFF_TOURNAMENT_SLUG else slug
    start_url = (
        reverse("hub_app_launch_kickoff")
        if key == KICKOFF_APP_ALIAS
        else reverse("hub_app_launch", kwargs={"app_key": key})
    )
    app_id = f"/app/{key}/"
    payload = {
        "name": "OwnLobby Hub",
        "short_name": "OL Hub",
        "description": "Participant Tournament Hub for matches, standings, schedule, and score reporting.",
        "id": app_id,
        "start_url": start_url,
        "scope": "/",
        "display": "standalone",
        "orientation": "portrait-primary",
        "background_color": "#0B0C0C",
        "theme_color": "#0B0C0C",
        "icons": _icon_entries(),
        "shortcuts": [
            {
                "name": "My Hub",
                "short_name": "Hub",
                "url": start_url,
                "icons": [
                    {
                        "src": static("ownlobby/icons/icon-192.png"),
                        "sizes": "192x192",
                        "type": "image/png",
                    }
                ],
            }
        ],
    }
    resp = HttpResponse(
        json.dumps(payload, indent=2),
        content_type="application/manifest+json; charset=utf-8",
    )
    resp["Cache-Control"] = "public, max-age=3600"
    return resp


@never_cache
@require_GET
def hub_install_view(request, app_key: str = KICKOFF_APP_ALIAS) -> HttpResponse:
    """Public, device-aware installation landing page for the OwnLobby Hub app."""
    from apps.tournaments.models import Tournament

    slug = resolve_hub_app_slug(app_key)
    if not slug:
        raise Http404
    key = KICKOFF_APP_ALIAS if slug == KICKOFF_TOURNAMENT_SLUG else slug
    tournament = (
        Tournament.objects.filter(slug=slug)
        .only("id", "name", "slug", "status")
        .first()
    )
    tournament_name = (
        tournament.name
        if tournament is not None
        else "OwnLobby eFootball Cup — Kickoff Edition"
    )
    install_path = (
        reverse("hub_app_install_kickoff")
        if key == KICKOFF_APP_ALIAS
        else reverse("hub_app_install", kwargs={"app_key": key})
    )
    launch_path = (
        reverse("hub_app_launch_kickoff")
        if key == KICKOFF_APP_ALIAS
        else reverse("hub_app_launch", kwargs={"app_key": key})
    )
    manifest_url = (
        reverse("hub_pwa_manifest_kickoff")
        if key == KICKOFF_APP_ALIAS
        else reverse("hub_pwa_manifest", kwargs={"app_key": key})
    )
    hub_url = reverse("tournaments:tournament_hub", kwargs={"slug": slug})

    install_abs_url = request.build_absolute_uri(install_path)
    parsed = urllib.parse.urlsplit(install_abs_url)
    scheme = parsed.scheme or ("https" if request.is_secure() else "http")
    chrome_intent_url = (
        "intent://"
        + install_abs_url.split("://", 1)[-1]
        + f"#Intent;scheme={scheme};package=com.android.chrome;"
        + "S.browser_fallback_url="
        + urllib.parse.quote(install_abs_url, safe="")
        + ";end"
    )

    ua = request.META.get("HTTP_USER_AGENT", "")
    is_samsung = "SamsungBrowser" in ua
    is_embedded = oauth.embedded_browser(request)
    platform = oauth.device_platform(request)

    ctx = {
        "app_key": key,
        "tournament_name": tournament_name,
        "tournament_slug": slug,
        "manifest_url": manifest_url,
        "launch_url": launch_path,
        "hub_url": hub_url,
        "install_abs_url": install_abs_url,
        "chrome_intent_url": chrome_intent_url,
        "embedded_browser": is_embedded,
        "device_platform": platform,
        "is_samsung_browser": is_samsung,
        "is_authenticated": request.user.is_authenticated,
        "username": request.user.username if request.user.is_authenticated else "",
    }
    return render(request, "tournaments/hub/install_app.html", ctx)


@never_cache
@require_GET
def hub_launch_view(request, app_key: str = KICKOFF_APP_ALIAS) -> HttpResponse:
    """Dedicated standalone ``start_url`` for OwnLobby Hub.

    - Authenticated users go straight to their Tournament Hub.
    - Signed-out users go to Sign In with ``next`` locked to the Tournament Hub.
    """
    slug = resolve_hub_app_slug(app_key)
    if not slug:
        raise Http404
    hub_url = reverse("tournaments:tournament_hub", kwargs={"slug": slug})
    if request.user.is_authenticated:
        return redirect(hub_url)
    login_url = reverse("account:login")
    return redirect(f"{login_url}?{urllib.parse.urlencode({'next': hub_url})}")


@require_GET
def service_worker_view(request) -> HttpResponse:
    """Serve the root-scoped service worker at ``/sw.js`` (never cached by browsers)."""
    cache_name = _cache_version()
    icon_192 = static("ownlobby/icons/icon-192.png")
    body = f"""/* OwnLobby Service Worker ({cache_name}) — Static-Only Secure Cache */
const CACHE_NAME = {json.dumps(cache_name)};
const PRECACHE_URLS = [{json.dumps(icon_192)}];
const BYPASS_PREFIXES = [
  '/account/', '/accounts/', '/admin/', '/api/', '/app/', '/draw/', '/j/', '/ws/', '/me/'
];
const OFFLINE_HTML = `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>Offline — OwnLobby Hub</title>
<style>
  body {{ margin:0; min-height:100vh; display:grid; place-items:center; background:#0B0C0C; color:#F6F1E7; font-family:Inter,system-ui,sans-serif; padding:24px; }}
  .card {{ max-width:380px; width:100%; background:#17181A; border:1px solid rgba(246,241,231,.14); border-radius:16px; padding:28px 22px; text-align:center; }}
  h1 {{ margin:0 0 8px; font-size:20px; font-weight:700; }}
  p {{ margin:0 0 18px; font-size:14px; line-height:1.5; color:#A8A39A; }}
  button {{ width:100%; min-height:46px; border:0; border-radius:10px; background:#E2B761; color:#0B0C0C; font-weight:700; font-size:15px; cursor:pointer; }}
</style>
</head>
<body>
  <div class="card">
    <h1>You are offline</h1>
    <p>Check your internet connection and tap Retry to reload OwnLobby Hub.</p>
    <button type="button" onclick="location.reload()">Retry</button>
  </div>
</body>
</html>`;

self.addEventListener('install', (event) => {{
  event.waitUntil(
    caches.open(CACHE_NAME)
      .then((cache) => cache.addAll(PRECACHE_URLS))
      .catch(() => undefined)
      .then(() => self.skipWaiting())
  );
}});

self.addEventListener('activate', (event) => {{
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k.startsWith('ownlobby-static-') && k !== CACHE_NAME).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
}});

function isSensitiveRequest(url) {{
  if (url.origin !== self.location.origin) return true;
  if (BYPASS_PREFIXES.some((p) => url.pathname.startsWith(p))) return true;
  if (url.pathname.includes('/hub/api/') || url.pathname.includes('/callback') || url.pathname.includes('/matches/')) return true;
  const qs = url.search || '';
  if (/[?&](code|state|token|nonce|csrf)=/i.test(qs)) return true;
  return false;
}}

self.addEventListener('fetch', (event) => {{
  const req = event.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (isSensitiveRequest(url)) return;

  // Always fetch HTML navigations fresh from network; never cache personalized/authenticated HTML.
  if (req.mode === 'navigate') {{
    event.respondWith(
      fetch(req).catch(() => new Response(OFFLINE_HTML, {{
        status: 503,
        headers: {{ 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store' }},
      }}))
    );
    return;
  }}

  // Cache ONLY public static assets under /static/.
  if (!url.pathname.startsWith('/static/') || !/\\.[a-f0-9]{{12}}\\./i.test(url.pathname)) return;
  event.respondWith(
    caches.open(CACHE_NAME).then((cache) => cache.match(req)).then((cached) => {{
      if (cached) return cached;
      const networkFetch = fetch(req).then((resp) => {{
        const cc = (resp.headers.get('Cache-Control') || '').toLowerCase();
        const hasCookie = resp.headers.has('Set-Cookie');
        if (resp.ok && resp.type === 'basic' && !hasCookie && !cc.includes('no-store') && !cc.includes('private')) {{
          const copy = resp.clone();
          caches.open(CACHE_NAME).then((cache) => cache.put(req, copy)).catch(() => undefined);
        }}
        return resp;
      }});
      return networkFetch;
    }})
  );
}});
"""
    resp = HttpResponse(body, content_type="application/javascript; charset=utf-8")
    resp["Cache-Control"] = "no-cache, no-store, must-revalidate"
    resp["Service-Worker-Allowed"] = "/"
    return resp
