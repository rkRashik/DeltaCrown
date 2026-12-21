# Zero-Cost Reliability, Isolation and Security Hardening program

Opened 2026-12-20. Context: the Supabase Free org exceeded its uncached-egress quota (8.1 GB of 5 GB; reset 2026-12-28) and the storage-degradation hotfix (PR #124) is live. Rules: $0, no production migration/config/media change, no merge or deploy without owner approval, synthetic data only, no aggressive production scanning. Public repo: no secrets, no private evidence, no exploit detail. Detailed evidence stays in the gitignored `Documents/CommunityLaunch/`.

## Permanent working policy (every phase)

- **Models:** Haiku for file discovery, documentation, log inspection, simple analysis and lightweight tasks. Sonnet for coordination, implementation, profiling, debugging and focused tests, at low reasoning unless justified. Opus only for critical architecture, complex security issues, recurring unresolved failures and high-risk final reviews.
- **Economy:** no parallel subagents, exhaustive scans or full test suites unless needed. Reuse findings recorded here, read only the relevant files, keep progress notes short so later sessions do not repeat finished work.
- **Skills/plugins/MCP:** check what is installed, use only what the task needs, install nothing unrelated.
- **Local workflow:** each phase works in its own worktree from the latest `origin/master`; uncommitted work in the main checkout is never touched. Local runs use `deltacrown.settings_media_qa` on `ops/docker-compose.test.yml` (`COMPETITION_APP_ENABLED=1`, a dummy `DJANGO_SECRET_KEY`, local `DATABASE_URL`/`DATABASE_URL_TEST`).
- **Provider dashboards, metrics and production verification** belong to the ChatGPT assistant (CHK list below); do not duplicate.

## Phase log

| Phase | Scope | State |
|---|---|---|
| 0-1 | ISO-01 isolation, PRs #124, #127, #130 | merged and deployed |
| 2 | EGR-01 bandwidth and egress investigation (this section's results) | **review gate**: no deploy, no production change |
| 3 | Media delivery fixes and compression | **review gate** (2026-12-21): PRs #133-#136 open, nothing merged or deployed |

Status key: **Confirmed** = proven from code or provider data; **Hypothesis** = plausible, not yet measured.

## Provider-verified facts (ChatGPT, 2026-12-20)

Egress 8.125 GB (peak pooler usage 2026-12-17 to 12-19); 6,876 expired sessions not cleaned; 50 tables without RLS; 50 duplicate-index findings; Data API disabled; **no confirmed bot attack**. These raise: EGR-02 (add expired-session cleanup, `clearsessions`, as its first step), SEC-01 (RLS on the 50 tables must be reviewed against the disabled Data API before any change), and a new P2 task **DB-01** (drop duplicate indexes: needs a migration, owner approval, off-hours and a rollback plan).

## Findings so far (read-only source audit, 2026-12-20)

| # | Finding | Confidence |
|---|---|---|
| F1 | Local `.env` carries a hosted `DATABASE_URL`; `manage.py`, runserver, shell, seeders and management commands inherit it. Only `settings_test*` had host checks. | Confirmed |
| F2 | `settings_test` imported runtime settings with real provider credentials (Cloudinary, Supabase S3, SMTP, Discord) in the environment, so a test could reach them. | Confirmed |
| F3 | Sessions use the DB backend (`SESSION_ENGINE=db`); every authenticated request reads the session row through the pooler. EGR-01: the row is only 232 B, so the cost is the per-request session + user reads (about 0.8 KB), not session size. | Confirmed |
| F4 | Without `REDIS_URL` the cache is per-process LocMem; cached homepage/Hub data is not shared and is lost on restart. | Confirmed (code) |
| F5 | Pooler egress (5.36 GB) is larger than storage egress (2.73 GB). Biggest suspects: large query payloads (JSON/text columns, unbounded lists), session rows, polling endpoints, and dev/test traffic against the hosted DB (F1). | Hypothesis |
| F6 | `robots.txt` does not disallow `/files/` governed media; crawlers may fetch derivatives and originals. | Confirmed (code); crawler volume Hypothesis |
| F7 | Client IP is taken from the first `X-Forwarded-For` entry (`deltacrown/middleware/logging.py`, `apps/accounts/views.py`); DRF throttle identity depends on `NUM_PROXIES`. The first entry is client-controlled, so per-IP limits may be bypassable. | Confirmed (code); exploitability Hypothesis |
| F8 | Repo contains test helper scripts with hard-coded local credentials (`scripts/setup_test_db.py`, `reset_test_db.py`). Local-only, but they belong in env vars. | Confirmed |
| F9 | Cloudinary "bot-like" traffic: no evidence yet. Could be crawlers, hotlinking, link previews or our own derivative fetches. | Unverified signal |

## EGR-01 results (Phase 2, 2026-12-20)

Method: `tests/perf/egress_probe.py` (committed; local PG on `ownlobby_test`, rolled back, synthetic data: 1 solo LIVE tournament, 24 players with 1024 px JPEG avatars, 12 round-1 matches, organizer). Per request it records SQL queries, duplicate queries, rows, **estimated DB payload** (sum of the text form of fetched values; an estimate of pooler bytes, not wire bytes), HTTP body bytes, gzip(6) bytes and cache headers. Reproduce with the command in the file header (about 25 s after the first DB build). Everything below is **Measured** unless marked **Estimate** or **Hypothesis**. Limits: local, 24 players (the N+1 items grow with roster size), the avatar JPEG is synthetic, no WebSocket, no CDN/edge, no real traffic mix.

### Measured cost per request

| Request | Queries (dup) | DB rows / est. bytes | Body bytes | gzip(6) | Cache-Control |
|---|---|---|---|---|---|
| Home (anon) | 39 (18) | 30 / 3.8 KB | 92.0 KB | 21.0 KB | no-cache |
| Tournament list (anon) | 6 (2) | 4 / 1.6 KB | 88.3 KB | 20.7 KB | none |
| **Detail (player)** | **100 (56)** | **279 / 92.8 KB** | 153.3 KB | 24.8 KB | none |
| Detail (anon) | 80 (45) | 265 / 90.0 KB | 136.3 KB | 22.4 KB | none |
| Detail state poll (every 45 s) | 5 | 15 / 1.4 KB | 2.8 KB | 0.5 KB | none |
| Leaderboard (anon) | 5 | 25 / 15.4 KB | 72.8 KB | 16.6 KB | none |
| Hub shell (player) | 72 (32) | 246 / 5.7 KB | 148.3 KB | 29.2 KB | none |
| **Hub API state** (every 20 s, 45 s with WS) | 30 (10) | 85 / 2.7 KB | 2.6 KB | 1.0 KB | no-store |
| Hub API announcements (every 15 s, 60 s with WS) | 8 | 5 / 1.4 KB | 0.1 KB | 0.1 KB | max-age 15 |
| **Hub API matches** | 38 (18) | 232 / 32.5 KB | 2.2 KB | 0.8 KB | max-age 10 |
| **Hub API bracket** | 27 (12) | 224 / 55.4 KB | 20.3 KB | 1.1 KB | max-age 15 |
| Hub API participants | 33 (24) | 30 / 10.1 KB | 5.7 KB | 0.5 KB | max-age 30 |
| Hub API unified | 32 (10) | 85 / 2.9 KB | 2.6 KB | 1.0 KB | max-age 10 |
| Match room (player) | 25 (5) | 81 / 31.7 KB | 111.5 KB | 25.1 KB | none |
| Match center state poll | 8 | 14 / 2.6 KB | 1.1 KB | 0.5 KB | none |
| Notifications unread-count / nav-preview | 4 / 7 | 3 / 0.7 KB, 5 / 1.0 KB | 12 B / 169 B | n/a | none |
| **TOC shell (organizer)** | 15 | 8 / 1.5 KB | **435.3 KB** | 54.5 KB | none |
| TOC API matches | 56 (38) | 186 / 64.5 KB | 15.4 KB | 1.2 KB | none |
| TOC API overview / participants / others | 8-33 | 5-29 / 1.5-5.4 KB | under 15 KB | | none |
| Avatar original, anon / player | 2 / 5 | 2-4 / 0.5-1.0 KB | **306.9 KB** (synthetic) | no gain (JPEG) | `private, no-store` |
| Avatar derivative icon 200 / 304 | 2 / 2 | 2 / 0.5 KB | 244 B / 0 | | `private, no-cache` + ETag |
| Avatar derivatives thumb / card / large / hero | 2 each | 0.5 KB | 1.0 / 32.8 / 147.0 / 204.4 KB | | `private, no-cache` + ETag |

Session row: 232-235 bytes. A 304 derivative still costs 2 queries (anon) and 5 queries (signed in: session, user row, profile, privacy). One signed-in request pays about 0.8 KB for the session + full `accounts_user` row (includes the password hash).

### Findings (ranked evidence)

| # | Finding | Evidence | Confidence |
|---|---|---|---|
| E1 | **Participant/organizer avatars bypass the derivative system.** Service-built `avatar_url` strings (`participant_identity.py`, Hub/TOC APIs, `dx_av`, `dc_avatar`) come from `profile.get_avatar_url()` and always point at the *original*. With `OWNLOBBY_PUBLIC_DERIVATIVES=1` the Detail page still emitted 24 original avatar URLs and 0 derivative ones. Originals are `private, no-store`, so the browser re-downloads every avatar on every page view, each through Django (session + profile + privacy queries) and storage. | Detail HTML: 119 `/files/` refs, 24 unique, all originals, flag on and off | Confirmed (code + probe); real original sizes Unmeasured (CHK-9) |
| E2 | **No response compression in the app.** No GZip/Brotli middleware; no `Content-Encoding` on any response. HTML is 5-8x larger than gzip(6): Detail 153 to 25 KB, Hub 148 to 29 KB, Match room 112 to 25 KB, TOC shell 435 to 54 KB, Home 92 to 21 KB. Whether Render or Cloudflare compresses at the edge is **Unverified** (CHK-9). | probe, `deltacrown/settings.py` MIDDLEWARE | Confirmed (app); edge Unverified |
| E3 | **Detail page is the biggest DB reader**: 80-100 queries and about 93 KB per view at 24 players (more than its own 153 KB body). 53 KB is full `tournaments_registration` rows (incl. `registration_data` JSON), 19.5 KB full `accounts_user` rows, N+1 per participant. About 55 duplicate queries. | per-query attribution in probe | Confirmed at 24 players; scaling to larger rosters Estimate (linear) |
| E4 | **Read amplification on live-data endpoints**: Hub bracket 55 KB DB for 20 KB JSON, Hub matches 32 KB for 2 KB (15x), TOC matches 65 KB for 15 KB, Match room 32 KB. Same N+1 registration/user pattern. | probe | Confirmed |
| E5 | **Polling is cheap in bytes, expensive in queries.** Hub per viewer without WebSocket: about 8 KB/min, 0.5 MB/hour on the wire; with WS about 0.2 MB/hour. But each state poll is 30 queries and each announcement poll 8, so one viewer is about 7,300 queries/hour. 100 concurrent viewers is about 730k queries/hour (**Estimate**). Hub polling is already visibility-aware, burst-guarded and stops on terminal states; `state` is `no-store` with no ETag, so every poll re-sends the full body. | `hub-engine.js` lines 18-23, 684; probe | Confirmed (code/probe); concurrency Estimate |
| E6 | **Session size is not the driver** (232 B/row, table 3.4 MB). The cost is per-request session + user row reads (about 0.8 KB, 2-3 queries), most visible on media requests (5 queries signed in vs 2 anonymous). Expired sessions (6,876) are hygiene, not egress. F3 downgraded. | probe, provider facts | Confirmed |
| E7 | **Latent bug: Hub roster API always returns 500.** `lobby_service.py:245` calls `CheckIn...select_related('user', 'team', 'registration')` but `CheckIn` has no `team` field (`Invalid field name(s) given in select_related: 'team'`). Seen on a solo tournament; not yet checked on a team tournament or whether the client calls it. | probe log | Confirmed error; impact Hypothesis |
| E8 | Notifications use SSE, not polling; unread count is tiny. Not an egress driver. `/notifications/stream/` keep-alive cost is Unmeasured. | code | Confirmed (code) |
| E9 | Homepage: 39 queries (18 duplicate) but only 3.8 KB DB and mostly cache-friendly; the 92 KB HTML is the cost, not the DB. | probe | Confirmed |

### Illustrative budget (Estimate, not a forecast)

Using only measured per-view numbers: **1,000 Detail views/day x 93 KB = 93 MB/day = 2.8 GB/month of pooler traffic** at a 24-player roster; the observed 5.36 GB pooler month is about 58k such views. Render side: the observed 438 MB/day equals about 2,900 uncompressed 153 KB Detail views, or about 18,000 gzipped ones; 24 uncached 300 KB avatars add 7 MB per Detail view if real originals are that large (unmeasured). Targets for Phase 3-4 below keep both under 4 GB/month with margin.

## Phase 3 results (2026-12-21)

Provider evidence (ChatGPT): 177 avatar objects, 12.97 MB; mean 73.3 KB, median 22.7 KB, P95 305 KB, max 968.6 KB; 40 above 100 KB, 4 above 500 KB. `OWNLOBBY_PUBLIC_DERIVATIVES` and `OWNLOBBY_MEDIA_MODE` exist in Render, values unverified; live `Content-Encoding` unverified.

| PR | Task | Content | State |
|---|---|---|---|
| #132 | audit | Phase 2 results, probe v2 (cold media fetch, timings), compression bench, this section | open |
| #133 | EGR-08 | **PR #133**  Hub roster 500 fix, solo + team regression tests | open |
| #134 | EGR-07 | **PR #134**  `SelectiveGZipMiddleware` (text only; skips media, streaming, SSE, `/files/`, already-encoded, `no-transform`); `OWNLOBBY_GZIP=0` disables | open |
| #135 | MED-04, MED-05 | `get_avatar_url(variant)` (icon/thumb) at ~60 call sites, avatars keep 3 variants, bounded `max-age=120, must-revalidate` only while plainly public, private stays `no-cache`; originals unchanged | open |
| #136 | MED-06 | **PR #136**  EXIF-orientation fix for derivatives, backfill `--max-source-mb` / `--sleep`, quality tests | open |

### Before / after (local, synthetic, 24 players; **not production savings**)

| Metric | Before | After | Source |
|---|---|---|---|
| Cold Detail view, avatar bytes (307 KB originals) | 7,373,712 B / 24 requests | 6,960 B | probe, #135 |
| Cold Detail view, avatar bytes (648 KB originals) | 15,563,952 B | 34,104 B | probe, #135 |
| Same, from the real distribution (mean 73 KB x 24) | about 1.75 MB | about 50-150 KB (**Estimate**, icons of real photos are 2-6 KB) | derived |
| Media queries per cold Detail view | 143 | 150 (one extra non-avatar image) | probe |
| Detail page queries / DB bytes / handler time | 100 / 95 KB / 243 ms | unchanged (query diet is EGR-03, not in this phase) | probe |
| 89 KB HTML page | 89,426 B | 20,577 B gzip, 1.95 ms CPU, +0.3 MB peak | `compression_bench.py`, #134 |
| 435 KB (tiled sample) | 435,000 B | 99,079 B, 10.5 ms, +0.6 MB peak | same |
| Detail HTML (probe, gzip 6) | 153 KB | 25 KB | probe |

Privacy: no `immutable`, no long max-age. A revocation reaches an already-loaded browser within 120 s at worst; private accounts, drafts and non-public teams never get a freshness window; the 304 path runs authorization first (tested, including a private-account 404 with a valid ETag).

### Limits and remaining checks
- Compression: CPU measured on a workstation, not Render's share; the tiled 435 KB sample overstates repetition. Whether Render/Cloudflare already compress is still unverified (CHK-9): diff `Content-Encoding` before/after deploy.
- Avatar savings need `OWNLOBBY_PUBLIC_DERIVATIVES=1` **and** derivatives to exist; until then a derivative URL costs a redirect to the original (60 s cache). Do not enable the flag before the batch run.
- Existing media: no on-request generation by design; the backfill command is the only path (batch, `--max-source-mb`, `--sleep`, owner approval, off-hours).
- Not done: tournament/team thumbnails already use derivative tags where templates import them (about 19 templates); remaining non-avatar `.url` call sites were not audited again. ICC-profile conversion to sRGB for wide-gamut photos is not done (profile is dropped). Team-tournament Hub pages and WebSocket traffic were not probed.
- Rollout order (owner approval at each step, none taken): merge #133, #134 (watch `/healthz/`, one page, SSE, compare bytes) then #135/#136; run the avatar backfill in small batches; set the flag; watch Render bandwidth and Supabase egress for 3 days; rollback = unset flag / `OWNLOBBY_GZIP=0` / revert.

## Phase 3 release readiness (2026-12-21)

**Integration:** #132-#136 merged into a throwaway branch with no conflicts; both overlapping files kept every fix (`compression_bench.py` identical in #132/#134; `derivatives.py` has `FIELD_VARIANTS`, `variants_for`, bounded cache and `exif_transpose` together). 98 targeted tests passed on the combined tree (compression, roster, avatar URLs, upload quality, derivative policy, CDN, list images, isolation) plus the origin-governor suite (17).
**CI coverage:** each PR adds its own regression step to `ownlobby-linux-smoke.yml` at a distinct anchor so merges stay conflict-free (#133 extends the account-regressions `manage.py test` line; #134-#136 add a pytest step with `--reuse-db` on the already-created `ownlobby_test`).
**Hardening done after review:** #136 backfill enforces the source budget **before** each record (all fields of the record counted; a record larger than the budget stops the run with its pk instead of being skipped), the cursor never passes a failed record, failed/deferred pks are printed as `retry: --pk ...`, arguments are validated (`--max-source-mb`, `--sleep` 0-60 s, `--max-errors`, `--pk`), and the run aborts after N consecutive provider failures (outage/throttling). #134 now also skips OAuth, JWT, password-reset, quick-join and clip-link routes; tests cover `no-transform`, SSE/streaming, WebSocket-style prefixes (WebSocket scope never reaches Django middleware), `Vary`/`Cache-Control` preservation, redirects and the `OWNLOBBY_GZIP=0` switch. #135 adds tests for flag-off URL identity, stale versions after re-upload (redirect to the authorized original, no stale bytes), private-account 404 with and without a validator, and evidence/payment/KYC never derivative-eligible or cacheable.

### Staged rollout (owner approval at each step; ChatGPT verifies, merges, deploys)
- **Stage A:** #132 (docs), #133 (roster fix), #134 (compression) after a baseline capture of live `Content-Encoding`, response sizes and CPU/RAM; rollback `OWNLOBBY_GZIP=0` or revert.
- **Stage B:** #135, #136 after integration checks; `OWNLOBBY_PUBLIC_DERIVATIVES` stays **off**, so URLs and behaviour are unchanged.
- **Stage C (only when Supabase storage access is restored):** dry run; one explicitly approved bounded batch (`--max-source-mb`, `--sleep`, `--limit`, small first); verify coverage (derivative exists for every avatar served); then enable the flag; watch Render bandwidth and Supabase egress for 3 days. Rollback: unset the flag.

## Remaining program (not started; Phase 4+)

| ID | Work | Why / evidence | Acceptance |
|---|---|---|---|
| DB-02 | Database query and pooler egress reduction: Detail N+1 (100 queries, 93 KB), Hub/TOC read amplification, projection with `only()`, shared per-tournament caches, slim per-request user/session reads | E3-E6 | `assertNumQueries` pins, probe DB bytes down 50%+ |
| MED-07 | Platform-wide non-avatar media: team/org/tournament/game/shop art through derivatives, remaining raw `.url` call sites, CSS backgrounds | audit gap | per-page image bytes before/after |
| MED-08 | Responsive delivery and future upload policy: `srcset`/`sizes`/lazy/decoding, decide whether to cap stored originals for new public uploads | owner decision | templates tests, upload policy doc |
| MED-09 | ICC/sRGB colour correctness: convert embedded profiles to sRGB before dropping them; test wide-gamut samples | derivatives drop profiles | colour-delta test |
| RT-01 | WebSocket and polling efficiency: ETag/304 or shared cache for Hub state, consolidate `state`/`unified`/`announcements`, back-off, WS fallback polling rates | E5 | queries per viewer-hour down 5x |
| BOT-01..03, SEC-01..06 | Bot classification, trusted-proxy IP, abuse controls, authorization sweep, headers/dependency audit | listed above | per task |
| MON-01 | Bandwidth monitoring and budget alerts: daily Render bandwidth and Supabase egress snapshot, 50/75/90% alerts of the free quota, post-deploy comparison checklist | no alerting today | alert fires in a dry run; runbook |

## Existing vs missing media optimization

| Capability | State | Evidence |
|---|---|---|
| Governed media route `/files/...` with record authorization, throttles, outage placeholder, origin gate | Implemented | `apps/common/media/{views,policy,origin,throttles}.py` |
| WebP derivatives (icon 128, thumb 320, card 640, large 960, hero 1280), content-versioned keys, same storage as original, never upscaled | Implemented, **default off** (`OWNLOBBY_PUBLIC_DERIVATIVES=0`); production value Unverified (CHK-1) | `derivatives.py`, `settings.py:733` |
| Derivative delivery: ETag/304, `private, max-age=900` (STABLE) or `no-cache` (REVALIDATE) | Implemented; avatars/banners/tournament art are REVALIDATE so every view still costs a request + 2-5 queries | `derivatives.POLICY`, probe |
| `{% media_derivative %}` / srcset template tags | Implemented in about 19 templates (Arena, tournament cards/list/hero, directories, public profile, shop) | grep |
| Backfill command and upload-time generation | Implemented (`generate_image_derivatives`, `note_upload`, 6 MB / 4 MP upload-time limits) | `derivatives.py` |
| Cloudinary public CDN for org brand art only (`hybrid` mode, `PublishedMedia` rows) | Implemented; production mode Unverified | `cdn.py`, `policy.CLOUDINARY_PUBLIC_FIELDS` |
| Upload validation: 10 MB image cap, MIME sniff, 20 MB platform cap, forbidden types | Implemented | `validators.py`, `validation.py` |
| **Derivatives for avatars in service-built URLs (participants, rosters, Hub/TOC/match room, leaderboards, follower lists)** | **Missing** (E1) | probe |
| **Immutable caching for versioned avatar/banner derivatives** | Missing (REVALIDATE only; needs an owner decision on revocation latency) | `derivatives.py` |
| **Compression of HTML/JSON** | Missing in app (edge Unverified) | E2 |
| **Downscale/re-encode of new originals at upload** (originals are stored as uploaded, up to 10 MB) | Missing; deliberately conservative ("originals never changed") | `derivatives.py` docstring |
| Crawler exclusion for `/files/` | Missing (MED-02) | F6 |
| Responsive `sizes`/lazy loading on avatar `<img>` in participant lists | Not audited in templates beyond `dx_av` | Hypothesis |
| Private evidence, payment proof, KYC, certificates | Correctly excluded: never derivative-eligible, never CDN, `private, no-store` | `PUBLIC_FIELDS`, `ALLOWED <= PUBLIC_FIELDS` assert |
| Google Drive clips | Links/uploads for clips only; not traced for bandwidth through Render | Unverified |

## Top 10 optimization opportunities (impact x risk)

| Rank | Opportunity | Impact | Risk | Task |
|---|---|---|---|---|
| 1 | Route every avatar `<img>` through one derivative-aware helper (icon/thumb), then backfill and enable derivatives | Render bandwidth + storage egress + media queries: very high | Low-medium: fallback to original exists; flag off = instant rollback | MED-04 | **PR #135** 
| 2 | Compress HTML/JSON (verify the edge first; else `GZipMiddleware`) | Render bandwidth about -80% on pages: very high | Low (CPU on a small instance, measure; BREACH note: Django masks CSRF tokens) | EGR-07 |
| 3 | Detail page query diet: `only()`/projection for registrations and users, one fetch per participant, no N+1 | Supabase pooler: about -70% of Detail DB bytes | Low-medium, `assertNumQueries` pins it | EGR-03 |
| 4 | Cache the public Detail/Leaderboard/Match-center HTML and public Hub JSON per tournament for 10-30 s (single instance LocMem is enough); per-user parts stay dynamic | Supabase queries and CPU: high during live events | Medium: per-user data and CSRF/CSP nonce must not leak (see `test_batch_c_reliability`) | EGR-04 |
| 5 | Hub `state`/`unified` and `matches`/`bracket`: shared per-tournament cache + ETag/304, projection | 30-56 queries per poll to about 3-6 | Medium | EGR-03/05 |
| 6 | Immutable cache headers for content-versioned avatar/banner derivative URLs | Removes most per-view avatar requests (each costs 2-5 queries even as 304) | Medium: profile privacy revocation visible in an already-cached browser until expiry; owner decision | MED-05 | **PR #135 (bounded 120 s revalidated, not immutable, per owner)** 
| 7 | Fix Hub roster 500 (`CheckIn.select_related('team')`) | Stops error traffic, restores feature | Low | EGR-08 |
| 8 | Slim the per-request user load (session + full user row, 3 queries on media) | About 0.8 KB x every authenticated request | Medium (auth path) | EGR-07 | Compress HTML/JSON: verify edge encoding (CHK-9), else add `GZipMiddleware` after `SecurityMiddleware`, skip already-compressed media and SSE | P0 | 3 | E2 | Measure CPU/latency on the probe first | CHK-9 | `Content-Encoding: gzip` on HTML/JSON, absent on `/files/`, `/notifications/stream/` and images; page tests green; Detail p95 latency not worse | -80% HTML/JSON bytes | One middleware line; rollback revert. Verify `/healthz/`, one page, SSE |
| EGR-08 | Fix Hub roster 500 (`lobby_service.py:245`) and add a regression test | P1 | 3 | E7 | Drop `'team'` from `select_related`, resolve team via registration | none | test: roster API 200 on solo and team tournaments | Removes an error path | Code only |
| MED-04 | **Phase 3 core:** one `avatar_variant_url(profile, variant)` helper used by `participant_identity`, Hub/TOC APIs, `dx_av`, `dc_avatar`, `user_avatar_tags`, follower lists, leaderboards; fall back to the original when no derivative exists | P0 | 3 | E1 | Sizes: icon for 24-40 px (retina: thumb), thumb/card elsewhere; add `srcset`/`loading=lazy`/`decoding=async` where `<img>` is built in templates | OL-07 | tests: no page emits an original avatar URL when the flag is on and a derivative exists; fallback test; `assertNumQueries` unchanged; probe shows avatar bytes per Detail view below 10% of today | Largest media saving | Behind the existing flag; rollback = flag off |
| MED-05 | Immutable caching (`private, max-age=31536000, immutable`) for content-versioned derivatives of avatars/banners | P1 | 3 | E1 | Owner decision first: accept up to the cache lifetime of revocation latency for private profiles, or keep `no-cache` for private accounts only | MED-04 | header tests per visibility case; private-account test | Removes per-view avatar requests | Header change; rollback revert |
| MED-06 | New uploads: for allow-listed public art only (avatar, banner, logo, thumbnail), generate derivatives at upload (exists) and optionally store a bounded original (e.g. longest side 2048 px, quality 85); never touch evidence, payment proof, KYC, certificates or existing originals | P2 | 3 | Missing capability | Owner decision on re-encoding originals; keep the existing upload-time limits | MED-04 | upload test per field class; private classes unchanged byte for byte | Caps future storage/egress | Flag-guarded |
| EGR-02 |
| 9 | `robots.txt` disallow `/files/` | Unknown (crawler volume Unverified) | Low | MED-02 |
| 10 | Shrink TOC shell (435 KB) and Home HTML (inline data/JSON), `clearsessions` hygiene | Organizer-only / small | Low | EGR-07, EGR-02 |

## Tasks

Priorities: P0 do now, P1 next, P2 later, P3 optional. Each task is split audit (A), implementation (I), verification (V) and production acceptance (P); production acceptance always needs owner approval and a rollback.

| ID | Task | Pri | Phase | Confidence / evidence | Proposed solution | Depends | Acceptance and tests | Expected benefit | Rollout / rollback |
|---|---|---|---|---|---|---|---|---|---|
| ISO-01 | Fail-closed dev/test/CI database and integration isolation | P0 | 0 | F1, F2 Confirmed | Guarded Postgres backend (`deltacrown/db_backend`) refuses non-local hosts unless `RENDER` is set and the process is not a test/CI context. **There is no hosted-database override** (removed in PR #127; `tests/test_db_isolation.py::test_there_is_no_hosted_override` enforces it): reaching a hosted DB from a workstation is not possible by design. Credential scrub runs after `.env` loads; `settings_test` scrubs provider credentials and forces locmem email | none | `tests/test_db_isolation.py` (12 tests, runs in the focused CI job); local suites pass on the guarded backend | Removes the path by which dev/test traffic reaches the hosted DB or providers | Ships as code; Render keeps working because `RENDER` is set. Rollback: revert the PR. Verify first deploy `/healthz/` and one DB page |
| ISO-02 | (`.env.example` with local-only URLs added in ISO-01) Move hard-coded local credentials out of scripts; add `.env.example` with a local-only DB URL and a one-command local DB recipe | P1 | 0 | F8 Confirmed | env vars, document `ops/docker-compose.test.yml` | ISO-01 | grep test for literal passwords; docs | Hygiene | docs/scripts only |
| ISO-03 | Guard destructive commands (`ops_reset_neon_schema`, `verify_clean_migrate`, restore drill) | P1 | 0 | A: already guarded by backend; commands also read `DATABASE_URL` directly | require `RENDER` absent + local host or an explicit typed confirmation | ISO-01 | unit tests per command | Defence in depth | code only |
| EGR-01 | **DONE 2026-12-20** (results above): measure per-endpoint DB bytes on a synthetic tournament workload (Home, Detail, Hub, Match Room, TOC, notifications, media) | P0 | 1 | E1-E9 Measured | Local PG + `pg_stat_statements` + response-size logging; separate rows returned from execution time | ISO-01 | table of bytes per request and per query; top 10 | Replaces guesses with numbers | none (local) |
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

## Recommended Phase 3 (media delivery and compression), in order

1. **CHK-9 first** (ChatGPT): edge compression, real avatar sizes, production values of `OWNLOBBY_PUBLIC_DERIVATIVES` / `OWNLOBBY_MEDIA_MODE`. Decides whether EGR-07 is code or already solved, and sizes the avatar saving.
2. **MED-04** helper and call-site migration, tests, probe re-run (target: Detail avatar bytes under 10% of baseline, query counts unchanged). Code only, flag still off.
3. **EGR-08** roster fix (tiny, independent).
4. **EGR-07** compression (only if CHK-9 says the edge does not compress); measure CPU on the probe.
5. Owner-approved production steps, each with rollback: `generate_image_derivatives --apply --model user_profile.userprofile` in small off-hours batches (reads originals, writes derivatives only), then `OWNLOBBY_PUBLIC_DERIVATIVES=1`, then MED-05 headers after the owner decides the revocation trade-off.
6. Re-measure Render bandwidth and Supabase egress for 3 days after each step; EGR-06 budget table from those numbers.
7. Phase 4 (separate): EGR-03/04/05 query diet and shared public caches for Detail/Hub, which targets pooler egress.

Acceptance for the phase: Render below about 150 MB/day on comparable traffic (about 4.5 GB/month, with the event running), Supabase uncached egress below 4 GB/month, no private/evidence/payment/KYC object served from a derivative or CDN path, `tests/test_db_isolation.py` and the media suites green.

## Roadmap

1. **Now (this PR):** ISO-01. Owner reviews; merge and deploy only on approval (deploy is a code-only change; Render keeps `RENDER` set).
2. **Before 2026-12-28 reset:** CHK-1..CHK-9 provider evidence (below); EGR-01 is done; Phase 3 above (MED-04, EGR-08, EGR-07) and MED-02/BOT-02 as small PRs.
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
- **CHK-9 Edge and media sizes (read-only, one request each):** `curl -sI -H "Accept-Encoding: br, gzip" https://<site>/tournaments/<live-slug>/` and one `/files/` avatar URL: report `Content-Encoding`, `Content-Length`, `Cache-Control`, `CF-Cache-Status` if any. Supabase storage: count, average and 95th-percentile `size` (bytes) of `user_profile` avatar objects, and the share above 500 KB. Render env var *names* for `OWNLOBBY_PUBLIC_DERIVATIVES` and `OWNLOBBY_MEDIA_MODE` with their values (not secrets).

Report each result as counts and dates; keep raw logs out of the repository.
