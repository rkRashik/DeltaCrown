# Zero-Cost Reliability, Isolation and Security Hardening program

Opened 2026-12-20. Context: the Supabase Free org exceeded its uncached-egress quota (8.1 GB of 5 GB; reset 2026-12-28) and the storage-degradation hotfix (PR #124) is live. Rules: $0, no production migration/config/media change, no merge or deploy without owner approval, synthetic data only, no aggressive production scanning. Public repo: no secrets, no private evidence, no exploit detail. Detailed evidence stays in the gitignored `Documents/CommunityLaunch/`.

Status key: **Confirmed** = proven from code or provider data; **Hypothesis** = plausible, not yet measured.

## Provider-verified facts (ChatGPT, 2026-12-20)

Egress 8.125 GB (peak pooler usage 2026-12-17 to 12-19); 6,876 expired sessions not cleaned; 50 tables without RLS; 50 duplicate-index findings; Data API disabled; **no confirmed bot attack**. These raise: EGR-02 (add expired-session cleanup, `clearsessions`, as its first step), SEC-01 (RLS on the 50 tables must be reviewed against the disabled Data API before any change), and a new P2 task **DB-01** (drop duplicate indexes: needs a migration, owner approval, off-hours and a rollback plan).

## Findings so far (read-only source audit, 2026-12-20)

| # | Finding | Confidence |
|---|---|---|
| F1 | Local `.env` carries a hosted `DATABASE_URL`; `manage.py`, runserver, shell, seeders and management commands inherit it. Only `settings_test*` had host checks. | Confirmed |
| F2 | `settings_test` imported runtime settings with real provider credentials (Cloudinary, Supabase S3, SMTP, Discord) in the environment, so a test could reach them. | Confirmed |
| F3 | Sessions use the DB backend (`SESSION_ENGINE=db`); every authenticated request reads the session row through the pooler. | Confirmed (code); egress share Hypothesis |
| F4 | Without `REDIS_URL` the cache is per-process LocMem; cached homepage/Hub data is not shared and is lost on restart. | Confirmed (code) |
| F5 | Pooler egress (5.36 GB) is larger than storage egress (2.73 GB). Biggest suspects: large query payloads (JSON/text columns, unbounded lists), session rows, polling endpoints, and dev/test traffic against the hosted DB (F1). | Hypothesis |
| F6 | `robots.txt` does not disallow `/files/` governed media; crawlers may fetch derivatives and originals. | Confirmed (code); crawler volume Hypothesis |
| F7 | Client IP is taken from the first `X-Forwarded-For` entry (`deltacrown/middleware/logging.py`, `apps/accounts/views.py`); DRF throttle identity depends on `NUM_PROXIES`. The first entry is client-controlled, so per-IP limits may be bypassable. | Confirmed (code); exploitability Hypothesis |
| F8 | Repo contains test helper scripts with hard-coded local credentials (`scripts/setup_test_db.py`, `reset_test_db.py`). Local-only, but they belong in env vars. | Confirmed |
| F9 | Cloudinary "bot-like" traffic: no evidence yet. Could be crawlers, hotlinking, link previews or our own derivative fetches. | Unverified signal |

## Tasks

Priorities: P0 do now, P1 next, P2 later, P3 optional. Each task is split audit (A), implementation (I), verification (V) and production acceptance (P); production acceptance always needs owner approval and a rollback.

| ID | Task | Pri | Phase | Confidence / evidence | Proposed solution | Depends | Acceptance and tests | Expected benefit | Rollout / rollback |
|---|---|---|---|---|---|---|---|---|---|
| ISO-01 | Fail-closed dev/test/CI database and integration isolation | P0 | 0 | F1, F2 Confirmed | Guarded Postgres backend (`deltacrown/db_backend`) refuses non-local hosts unless `RENDER` and not a test/CI context; override needs the exact host, never works in tests and is read-only (client-side statement filter + server default); credential scrub runs after `.env` loads; `settings_test` scrubs provider credentials and forces locmem email | none | `tests/test_db_isolation.py` (12 tests, runs in the focused CI job); local suites pass on the guarded backend | Removes the path by which dev/test traffic reaches the hosted DB or providers | Ships as code; Render keeps working because `RENDER` is set. Rollback: revert the PR. Verify first deploy `/healthz/` and one DB page |
| ISO-02 | (`.env.example` with local-only URLs added in ISO-01) Move hard-coded local credentials out of scripts; add `.env.example` with a local-only DB URL and a one-command local DB recipe | P1 | 0 | F8 Confirmed | env vars, document `ops/docker-compose.test.yml` | ISO-01 | grep test for literal passwords; docs | Hygiene | docs/scripts only |
| ISO-03 | Guard destructive commands (`ops_reset_neon_schema`, `verify_clean_migrate`, restore drill) | P1 | 0 | A: already guarded by backend; commands also read `DATABASE_URL` directly | require `RENDER` absent + local host or an explicit typed confirmation | ISO-01 | unit tests per command | Defence in depth | code only |
| EGR-01 | Measure per-endpoint DB bytes on a synthetic tournament workload (Home, Arena, Detail, Hub, Match Room, TOC, notifications) | P0 | 1 | F5 Hypothesis | Local PG + `pg_stat_statements` + response-size logging; separate rows returned from execution time | ISO-01 | table of bytes per request and per query; top 10 | Replaces guesses with numbers | none (local) |
| EGR-02 | Cut session-row traffic (F3): cache-backed sessions only with a persistent shared cache, or shrink the session payload and avoid `save` on anonymous/static-like requests | P1 | 1 | F3 | Decide after EGR-01; `cached_db` was deliberately removed (revocation), so keep DB truth and reduce payload | EGR-01 | session size histogram; auth tests | Fewer pooler bytes per request | Config + code; rollback revert |
| EGR-03 | Query projection and pagination pass on the top EGR-01 offenders (`only()`/`defer()`, bounded lists, no large JSON in list views) | P1 | 1 | Hypothesis | Per-view minimal diffs with `assertNumQueries` and payload-size assertions | EGR-01 | before/after bytes; regression tests | Target pooler egress below 4 GB/month total with headroom | Per-PR deploy; revert |
| EGR-04 | Shared cache for hot public reads (homepage, leaderboards, tournament list) with explicit TTL/invalidation; free Redis only if already provisioned | P1 | 1 | F4 | Reuse `public_cache_get_or_set`; add short TTLs | EGR-01 | hit-rate log; invalidation tests | Fewer repeated reads | Flag-guarded |
| EGR-05 | Polling audit: confirm every `setInterval` that fetches is visibility-aware, backs off, and shares one timer | P1 | 1 | Confirmed 30 s / 45 s pollers exist in static JS; cost Hypothesis | Pause when hidden, exponential backoff, ETag/304 | EGR-01 | JS unit or contract tests | Lower idle egress | Static assets; revert |
| EGR-06 | Monthly egress budget model (below 4 GB) published from EGR-01 numbers | P1 | 1 | derived | Table: page views x bytes + writes + tournament peak | EGR-01..05 | owner-readable budget | Planning | docs |
| MED-01 | Image delivery audit: originals vs derivatives, cache headers, `Vary`, `Cache-Control`, ETag, lazy/responsive images, WebP coverage | P1 | 2 | Extends OL-05/OL-07 | Measure request sizes on synthetic pages; extend derivative use only for allow-listed public artwork | OL-05 | per-page image bytes before/after | Lower storage and Cloudinary bandwidth | Never public-CDN private/KYC/evidence/payment media; no media migration or deletion |
| MED-02 | Disallow `/files/` and derivative paths for crawlers in `robots.txt` (public artwork reaches search through page markup/CDN) | P1 | 2 | F6 | One robots line + test; keep sitemaps | none | test_robots | Stops crawler fetches of media origin | Revert one line |
| MED-03 | Hotlink and referrer policy for public artwork (Cloudflare rule or `Referer` check on public derivatives) | P2 | 2 | needs provider evidence (CHK-3) | decide after CHK-3 | CHK-3 | synthetic referer tests | Stops third-party bandwidth use | provider + code |
| BOT-01 | Classify traffic: crawlers vs hotlinking vs scraping vs fake signups vs credential attacks, from Cloudflare/Render/Cloudinary logs | P0 | 3 | F9 Unverified | Provider-side evidence only (see CHK-3..6); no blocking before evidence | none | evidence table by class with counts | Decides all later mitigation | none |
| BOT-02 | Correct trusted-proxy client IP: take the address appended by the trusted edge (hop count or `CF-Connecting-IP` only when the request came through Cloudflare); set DRF `NUM_PROXIES`; one shared helper | P1 | 3 | F7 | Single `get_client_ip()` used by logging, accounts, throttles, media | CHK-4 for the real hop count | tests with spoofed XFF; throttle keys not attacker-controlled | Makes rate limits and audit logs trustworthy | Code; revert; verify login still works from mobile |
| BOT-03 | Progressive abuse controls on signup/login/OTP: per-account and per-IP counters with cool-downs, honeypot, disposable-domain log-only first; CAPTCHA only if evidence shows automated signups | P2 | 3 | after BOT-01 | log-only, then enforce | BOT-01, BOT-02 | synthetic abuse tests; no regression for Google sign-in, Messenger, mobile NAT | Reduces fake accounts | Flag-guarded |
| SEC-01 | Re-verify OL-01 containment (Data API off, RLS, grants) with provider read-only checks | P0 | 4 | extends OL-01 VERIFYING | CHK-7 | provider | checklist signed | Confirms no direct public DB path | none |
| SEC-02 | Authorization sweep: object-level checks on TOC/organizer/admin endpoints, result and dispute integrity, wallet/payment views | P1 | 4 | Not yet audited | Read-only review, then synthetic tests per gap | none | per-endpoint test matrix | Prevents privilege escalation | per fix |
| SEC-03 | Upload/SSRF/open-redirect review (`evidence_url`, avatar URLs, OAuth `next`, clip links) | P1 | 4 | Not yet audited | validate scheme/host, no server-side fetch of user URLs | none | tests | Closes classic web bugs | per fix |
| SEC-04 | Dependency and header review (pip-audit/`pip check` in CI, CSP, cookies) against current official docs and OWASP | P1 | 4 | Not yet run | add `pip-audit` job (free) in CI | none | CI green; advisories triaged | Known-CVE coverage | CI only |
| SEC-05 | Backup/recovery and incident runbook (free-tier): what is backed up, restore drill, who does what on an outage | P1 | 4 | OL-13 gate | Reuse restore drill (guarded by ISO-03) | ISO-03 | drill evidence | Recoverability | docs |
| SEC-06 | Secrets hygiene: rotate W009 signing key (open), confirm no secrets in Git history | P1 | 4 | Open item | owner decision | owner | rotation record kept off-repo | Lowers compromise impact | owner-run |

## Roadmap

1. **Now (this PR):** ISO-01. Owner reviews; merge and deploy only on approval (deploy is a code-only change; Render keeps `RENDER` set).
2. **Before 2026-12-28 reset:** CHK-1..CHK-8 provider evidence (below) and EGR-01 measurements; MED-02 and BOT-02 as small PRs.
3. **January:** EGR-02..05, MED-01, SEC-02..04 in small PRs, each with before/after numbers.
4. **Ongoing:** BOT-03 only if BOT-01 shows automated abuse; EGR-06 budget refreshed monthly.

## Provider checks for the ChatGPT assistant (read-only; do not paste secrets or private user data back into the repo)

- **CHK-1 Render:** which service/branch/commit is live; instance count and plan; env var *names* only for `DATABASE_URL`, `RENDER`, `REDIS_URL`, `OWNLOBBY_MEDIA_MODE`, `MEDIA_*`, `SESSION_ENGINE` (confirm `RENDER` is set); recent deploy events; request/response metrics 12-20 to 12-21.
- **CHK-2 Supabase:** usage page egress by service per day for the billing period (Database/Pooler vs Storage vs Realtime/Auth); which project the production `DATABASE_URL` points to; `pg_stat_statements` top 20 by total rows/bytes if enabled; session table size; connection counts per role/app; confirm the Data API is still disabled; advisors (security/performance).
- **CHK-3 Cloudinary:** last 30 days of bandwidth, transformations and requests by day; top 20 assets and top referrers/domains; request user-agent and country breakdown if available; whether any traffic bypasses our domain (hotlinking); remaining credits.
- **CHK-4 Cloudflare (if proxied):** requests by user-agent class, country, ASN, top paths and status codes for 7 days; bot score distribution; rate-limiting or WAF events; the number of proxy hops before Render (for BOT-02).
- **CHK-5 Render logs:** counts only, by hour: `/files/` and `/files/derived/` hits by status; `/api/` top paths; 429/401/403 counts; signup and login POST counts and failure ratio; top User-Agent strings. No raw IPs or user identifiers in anything sent back.
- **CHK-6 App data (read-only SQL, aggregate only):** user signups per day for 60 days; share with unverified email or no activity; duplicate-domain concentration; login failure counters if stored.
- **CHK-7 Security posture:** RLS enabled on exposed schemas, grants for `anon`/`authenticated`, storage bucket public/private flags, Supabase Auth settings, API keys age.
- **CHK-8 GitHub:** all required checks green on the PR head commit; dependabot/secret-scanning alerts open count (numbers only).

Report each result as counts and dates; keep raw logs out of the repository.
