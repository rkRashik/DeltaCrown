"""PWA Web App Manifest & Service Worker endpoints served at origin root.

Serving ``/manifest.webmanifest`` and ``/sw.js`` at root scope ensures Chrome,
Samsung Internet, Edge, and iOS Safari treat the entire OwnLobby origin (``/``,
``/tournaments/<slug>/hub/``, ``/account/login/``) as part of the standalone
installable web app.

Security contract for ``/sw.js``:
- NEVER caches authenticated HTML pages, API endpoints, OAuth callbacks,
  tokens, CSRF endpoints, or non-GET requests.
- Caches ONLY public static assets under ``/static/`` with automatic version
  purging on every new release.
"""
from __future__ import annotations

import json
import os

from django.conf import settings
from django.http import HttpResponse
from django.templatetags.static import static
from django.views.decorators.http import require_GET


def _cache_version() -> str:
    raw = (
        os.getenv("RENDER_GIT_COMMIT", "")[:10]
        or str(getattr(settings, "STATIC_VERSION", "") or "")
        or "ownlobby-v1"
    )
    safe = "".join(ch for ch in raw if ch.isalnum() or ch in "-_.")[:24] or "v1"
    return f"ownlobby-static-{safe}"


@require_GET
def web_manifest_view(request) -> HttpResponse:
    """Serve the OwnLobby Web App Manifest at ``/manifest.webmanifest``."""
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
        "icons": [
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
        ],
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
def service_worker_view(request) -> HttpResponse:
    """Serve the root-scoped service worker at ``/sw.js`` (never cached by browsers)."""
    cache_name = _cache_version()
    icon_192 = static("ownlobby/icons/icon-192.png")
    body = f"""/* OwnLobby Service Worker ({cache_name}) — Static-Only Secure Cache */
const CACHE_NAME = {json.dumps(cache_name)};
const PRECACHE_URLS = [{json.dumps(icon_192)}];
const BYPASS_PREFIXES = [
  '/account/', '/accounts/', '/admin/', '/api/', '/draw/', '/j/', '/ws/', '/me/'
];
const OFFLINE_HTML = `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>Offline — OwnLobby</title>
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
    <p>Check your internet connection and tap Retry to reload OwnLobby.</p>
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
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
}});

function isSensitiveRequest(url) {{
  if (url.origin !== self.location.origin) return true;
  if (BYPASS_PREFIXES.some((p) => url.pathname.startsWith(p))) return true;
  if (url.pathname.includes('/hub/api/') || url.pathname.includes('/callback')) return true;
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
  if (!url.pathname.startsWith('/static/')) return;
  event.respondWith(
    caches.match(req).then((cached) => {{
      const networkFetch = fetch(req).then((resp) => {{
        const cc = (resp.headers.get('Cache-Control') || '').toLowerCase();
        const hasCookie = resp.headers.has('Set-Cookie');
        if (resp.ok && resp.type === 'basic' && !hasCookie && !cc.includes('no-store') && !cc.includes('private')) {{
          const copy = resp.clone();
          caches.open(CACHE_NAME).then((cache) => cache.put(req, copy)).catch(() => undefined);
        }}
        return resp;
      }});
      return cached || networkFetch;
    }})
  );
}});
"""
    resp = HttpResponse(body, content_type="application/javascript; charset=utf-8")
    resp["Cache-Control"] = "no-cache, no-store, must-revalidate"
    resp["Service-Worker-Allowed"] = "/"
    return resp
