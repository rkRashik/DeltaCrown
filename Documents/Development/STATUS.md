# Current status

Snapshot 2026-11-10. Older dated entries (OL-INC-01 incident, OL-01 verification matrix, OL-04-B, OL-12, OL-13 sprints) were removed from this file in the documentation cleanup; they remain in Git history of `Documents/Development/STATUS.md` at master `7afd6f68` and earlier.

## Production

* LIVE on master `7afd6f68d37793a0ee376b3aaf4115c84230df88` (Render deploy `dep-dbpk6jbbc2fs73ae5m9g`, manual deploy, live 16:19 UTC 2026-11-10; verified read-only through the Render API). Auto-deploy is OFF.
* Rollback target: `044b9cfb836281868dd37d95c4e944babfcf1e4b` (PR #74, deploy `dep-dbop5b9srm7s73cma4c0`). No migrations, dependency or settings differences between the two. Procedure: [deployment.md](../../docs/operations/deployment.md#rollback).
* Live content: PRs #72-#76 and #78-#82 (#77 is the only one in that range not merged; branding/SEO, eFootball pilot readiness, release QA, Batch 0A route fixes, public UI/UX Sprint 1 Batches A-E including the login open-redirect and password-change 500 fixes).

## Community launch (2026-12-08)

* Program started on `feature/community-launch` from master `691f9ebd` (matches the 2026-12-08 audit; production reported on the same revision). Plan and checklists: [COMMUNITY_LAUNCH](COMMUNITY_LAUNCH.md); tasks CL-01 to CL-06 in [BACKLOG](BACKLOG.md#community-launch-cl).
* CL-01 (Sprint 1) code complete on the branch, not merged or deployed. The OTP brand-string baseline failure is fixed there.
* CL-02 (2026-12-09) built on the branch, not merged or deployed: Quick Join for every game (English, visual first), TOC "How players join" (Quick link, OwnLobby form, Google Form), Admin → Add player. Two additive migrations (join links, email-code login purpose).
* Local verification runs only on the disposable test database (`ops/docker-compose.test.yml`, port 5433).

## Open

* PR #77, wallet PIN (6-digit policy, verified changes, shared lockout): reviewed, mergeable, no migrations, **not live**. Residual wallet risk until it ships: withdrawal requests are reachable and processed by staff in the Django admin, so verify each request. The lockout in `withdraw_request` and `pin_verify` is not atomic even after #77 (follow-up needed). See [security.md](../../docs/operations/security.md#wallet-and-coins).
* Draft PR #47 (inactive QA I/O deadline contracts): not live, leave untouched.
* Found 2026-12-09, not fixed yet: creating a duplicate Game Passport returns 500 (`game_passports_api.py` passes `message=` to `duplicate_error_response`), and `apps/user_profile/tests/test_phase7b_game_passports_ui_api.py` (6 tests) still posts the retired payload shape.
* Not verified at launch: a pre-deploy Supabase backup (confirm one exists), live Google OAuth callback and email delivery, Redis and memory behaviour under real traffic, real-device and non-Chromium QA.
* OL-13 formal launch acceptance and the OL-01 provider-side verification need owner evidence (see BACKLOG).

## Standing constraints

* Celery worker/beat OFF; scheduled work via the lifecycle cron endpoint. Render Free 512 MB.
* Supabase Data API stays disabled (OL-01). Direct Django PostgreSQL access is retained.
* Media: `OWNLOBBY_MEDIA_MODE` default `legacy`; do not switch modes or enable derivatives/CDN flags without an approved plan ([integrations.md](../../docs/operations/integrations.md#media-storage)).
* Known baseline test failures (identical on master): OTP brand-string test, notification nav-preview serialization (11), legacy template-existence tests, homepage-context-removal setup errors.
* Tailwind runtime script still loaded; removal needs a full visual pass.
