# Current status

* 2026-12-26 User profile core candidate (feat/profile-core, TUI-59, on top of #190): Game IDs save, edit and unlink for every game, organizers and team pages see the real ID, new Game passports page. Needs `migrate games` (0016) and `migrate user_profile` (0050), data only. Full local suite in eight parts: no failure that master does not have. PR #191 (fix/live-core) carries the urgent part for the live site without a migration.
* 2026-12-26 Team and Organization candidate (feat/team-org-phase, TUI-58), stacked on feat/toc-rewards-and-games: joining rules, Team HQ, Find a team, organization create, settings and directory, and server fixes for showdown results, room reset, coin top-ups and team rankings. No migration. Local checks: organization, competition and economy tests show nothing that master does not also fail, screens checked in both themes on phone and desktop. Not merged or deployed.
* 2026-12-26 Live: master `81b6ce11` (PR #188 form fixes, `STATIC_VERSION=2026-12-26-forms`); a third-place match was added to the live eFootball Cup for 2026-12-27 at 21:00 Dhaka, before the final at 22:00.
* 2026-12-26 Prizes, messages and other games candidate (feat/toc-rewards-and-games, TCR-38 to TCR-46), stacked on the TOC rebuild: prizes sent from the TOC, in-game eFootball bracket reading, Valorant, MLBB, PUBG Mobile and Free Fire events played locally from sign-up to results, Hub and event page audit, messages that now reach people. Migration: tournaments 0077 (two new columns; prizes with money only move out of the coins column). Not merged or deployed; waits for the 27 December final and the owner's review.
* 2026-12-26 Live form fixes (PR #188, `fix/live-form-tokens`, TCR-37): refused forms, the publish guard and Dropzone reservations, from master, no migration. Included in the TOC rebuild branch, which also closes TCR-36. Not merged or deployed.
* 2026-12-26 TOC rebuild candidate (feat/toc-rebuild, TCR-34, TCR-35, TUI-30), stacked on #185 and #186: new organizer workspace for every screen, role and format. Local checks: every control clicked on three events, six formats played to published results, `verify_ownlobby` and documentation checks clean, wide test comparison shows no test that passes on master and fails here. No migration of its own; #185 and #186 bring tournaments 0075 and 0076. Not merged or deployed; waits for the 27 December final.
* 2026-12-25 Live: master `da9a1b76` (PR #177 visitor page cache and disk image cache, PR #178 TOC save fix, busy save buttons and penalty display; `STATIC_VERSION=2026-12-25-toc`). Event page polish candidate (fix/event-page-polish, TCR-29 to TCR-31): planned knockout slots in Fixtures, short stage codes, BO only above BO1, one stage path in the hero. No migration; static files changed, so a new `STATIC_VERSION` comes with the deploy.
* 2026-12-25 TOC save fix candidate (fix/toc-save-result, PERF-12, PERF-13, TCR-28): result saves no longer wait on a dead Redis result backend, save buttons lock until the server answers, and penalty shoot-outs show in the TOC, Hub and Detail. No migration; static files changed, so a new `STATIC_VERSION` is needed on deploy.
* 2026-12-24 Live: master `81ad56ac` (UI release and organization settings, migrations 0050 and 0051 applied through a one-time build command, since restored; `STATIC_VERSION=2026-12-24-org`). Speed audit (PERF in BACKLOG): PR #176 cuts event page queries 94 to 53, Arena 62 to 49, Teams hub cache 10 s to 2 min. No migration.
* 2026-12-24 #160 organization settings, second step after the UI release (`8fdbf6cc`): branch updated with master, CI pending. Needs `migrate` for organizations 0050 and 0051 (new nullable or defaulted columns and one new table) on Render before or right with the deploy; merge only when that step is approved and scheduled.
* 2026-12-24 UI release (TUI): PRs #148, #150-#153, #156-#159, #161, #162, #167, #171, #173 and docs #154 combined on `release/ui-2026-12-24` from master `3e7ded63` (keeps #172 and #174). Display and template changes, no migration. Held back: #160 (organization settings) adds organizations 0050 and 0051 and Render does not migrate on deploy, so it ships in a separate step with an approved migrate. Visitors get the new styles only after `STATIC_VERSION` changes in Render.
* 2026-12-24 INC-02 production outage, mitigated: the Upstash Redis free plan hit its 500,000-request limit on 2026-12-23 about 12:52 UTC and every page returned 500. Since 2026-12-24 03:18 UTC production runs master `045edbae` (PR #163) with `REDIS_DISABLED=1`: cache, websockets and the task publisher use process memory (one Daphne process, no Celery worker). Home, tournaments, Arena and the live event pages returned 200 after the deploy and the new instance logged no Redis errors. Rollback target `3fa26926` without `REDIS_DISABLED`, only once the quota resets. Follow-ups INC-02-F1 to F4 in BACKLOG.
* 2026-12-24 TOC control room (TCR, BACKLOG): stage-aware Schedule with one-step knockout round scheduling and planned kick-offs for Quarter-final, Semi-final and Final slots (`config.knockout_plan`, no migration), rebuilt Standings knockout view, Brackets and Overview labels. Branch `fix/toc-control-room`, not merged or deployed; owner tests on a local replica of the live event first.
* 2026-12-24 tournament audit fixes: P1 (#165), P2 (#168) and P3 (#169) merged, master `4f8e7d65`. Not deployed yet: production runs `045edbae`; all display or notification changes, no migration. Owner items: TA-09, TA-13, INC-02-F3, F4.
* 2026-12-24 tournament audit (TA-01 to TA-13 in BACKLOG): the live Detail and Hub knockout brackets are correct; the standalone `/bracket/` page, the Detail stage road (Quarter-finals missing) and double-elimination lanes are wrong; names and match codes differ between pages.
* 2026-12-23 TUI-42 bracket redesign candidate: Detail and Hub knockout brackets use the new Tree and Matches views (dark and light, phone to desktop). Display-only, no migration. Needs merge and a manual Render deploy.
* 2026-12-23 TUI-41 bracket fix candidate: Group + Playoff Detail and Hub brackets no longer show group fixtures as knockout matches; Detail shows the full tree with byes. Display-only, no migration. Needs merge and a manual Render deploy.

* 2026-12-22 ML-01 follow-up candidate: public match playback uses a bounded-memory Drive stream under ASGI and supports organizer-selected YouTube playback. The optional provider adds one nullable field in 0074 and needs migration before deployment.

* 2026-12-22 ML-01 candidate: public match media has separate highlight, clip and full-recording sections. The library retains explicit publication.

* 2026-12-19 Tournament interface redesign (TUI) implemented in the `feat/tournament-ui-redesign` worktree, uncommitted: Hub (dark and light), Detail, Match Center and Arena on one token file; old skins and `_arena_mobile.html` removed. Local checks: 14 Hub, Detail and Match Center test files, `apps/siteui` and the image policy test pass; `verify_ownlobby.py --collect-static` has no new failures; contrast scan of every Hub tab in both themes at 390 and 1440 px is clean. Not checked: Safari, Firefox, physical phones. Owner review pending; no merge or deploy.
* 2026-12-20 TUI-17 (platform redesign, page 1): Home rebuilt as one responsive page on the competition tokens; next pages TUI-18 to TUI-21 (tournament list, profile, team, dashboard).
* 2026-12-20 TUI-16 (fourth owner review): bracket connectors, Rules timeline, My matches rebuild, full eFootball stat screen, Google Drive highlights, semi-finalists on third place. No migration. Render autoDeploy is off, so a release is a manual deploy.
* 2026-12-20 TUI-15 (third owner review): 11 fixes across Detail, Hub, Match Center, Arena and the match room; the in-game room number is shown only once a host enters one. Targeted tests, verify, documentation, hygiene and whitespace checks pass. Owner review pending; no merge or deploy.
* 2026-12-19 TUI-11 to 14 (second owner review): Detail rebuilt from partials on the approved prototype; site-wide dark and light theme (`ol-theme`, nav toggle) on Detail, Hub, Match Center and Arena, other pages stay dark; Hub fidelity pass (sidebar event card, icon status chip, centred match cards). 439 targeted tests run, 438 pass and 1 is skipped; verify, documentation, hygiene and whitespace checks clean; 116-view contrast scan in both themes has no real failures left. Owner review pending; no merge or deploy.
* 2026-12-19 Share Clips release candidate on `feat/share-clips-release` (from master `d6d9be11`). New guest page, Hub tab and Match Room modal share one uploader; TOC Media Submissions has a setup path. Security hardening: in-flight Drive URLs are killed on revoke or disable, completion is bound to the session's own Drive file, Drive free space is checked, abandoned files are finalized or trashed, no default Drive folder. Additive migrations `0069` and `0070`. Not deployed: needs production Drive authorization by the organizer. See [integrations](../../docs/operations/integrations.md#share-clips-google-drive).

* 2026-12-17 CL-07 candidate: per-attempt Google authentication state, verified identity claims, dedicated Hub PWA entry and streamlined Hub header. Remote regression CI and physical device sign-off pending; active tournament data unchanged.

## Change log (2026-12-15)

* **OL-16 independent follow-up.** Validated the clean broadcast URL in release smoke. Hub standings follow the same effective status as the tournament header, with initials available when portraits fail. The TOC scheduling wizard groups the server preview by matchday. A fresh LAN rehearsal has a separate database and evidence workspace.

* **OL-16 readiness program.** The initial owner rehearsal rejected visual and functional acceptance. The private register tracks OL-R01–OL-R18 against all seven phase reports and 36 screenshots, including three older reference captures. The archive and original rehearsal remain separate from the disposable verification database.
* **0 · Integrity.** `2318c539` reconciles draw snapshots. `c9a95d9b` separates room views and recovers per-viewer state. Browser checks verified the full late-join roster, organizer access and reopened results.
* **1–2 · Participant experience and draw.** `c2cd8cf1` adds My Group, shared compact standings, a solo player directory, draw scheduling and clean broadcast output. Browser checks covered 320, 390, 430 and 1440px. Physical-device capture and wake lock still need owner verification.
* **3 · Scheduling.** `cb1f784c` adds a server preview and conflict-checked publishing in the existing wizard. Organizer browser verification used the rehearsal copy with notifications disabled. `576f4cfd` prevents repeated schedule adjustments and reuses an existing playoff bracket on a matching retry.
* **4–5 · Match and completion.** `3e5c5b08` settles result mismatches and renders stage-specific official scores. Two separate participant sessions reached readiness, reported blind scores, produced a mismatch and recovered the verified result. The organizer completed 24 group fixtures and seven knockout fixtures on the rehearsal copy, including a walkover, then published placements twice to confirm repeatability.
* **6 · Integrated verification.** The private dashboard has 22 checks with existing evidence retained. 189 focused PostgreSQL tests passed. Browser verification covered data persistence, original image attachments and exports. The owner’s visual review and fresh manual tournament rehearsal remain release gates.


* OL-16 match follow-up. The local review compares the assigned lobby and Match Room against the owner’s `2f7ba5c4` baseline.
* OL-16 visual follow-up. The owner requested a new visual direction after reviewing the first candidate. The draft now presents the Hub, Match Lobby and rewards with the scoped competition design system in [DESIGN.md](../../DESIGN.md). The consolidated local review remains the acceptance gate.
* [OL-16](BACKLOG.md#ol-16) brings the state-aware Hub and mobile Hub redesign into [draft PR #107](https://github.com/rkRashik/DeltaCrown/pull/107). A consolidated local review covers the earlier entry and rewards changes alongside lifecycle, match and format fixtures. The release awaits final owner acceptance.

* CL-07 Quick Join browser handoff and Google retry candidate: Android gets a user-triggered Chrome action before email sign-in with a copyable fallback. OAuth starts on its callback origin; missing or invalid session state still refuses authentication, but a signed Quick Join routing hint permits a safe restart. Local isolated PostgreSQL: 89 focused tests passed. Actual Messenger-to-Chrome and Google provider callback on physical phones remain owner checks. Prior live rollback commit: 4f81a8a5.

## Change log (2026-12-14)

* [OL-16](BACKLOG.md#ol-16) updates the homepage featured action and introduces the shared Detail and Hub rewards board. Local owner review is pending.
* [CL-08](BACKLOG.md#cl-08) adds Google photo fallback and name/language defaults on Google sign-in. The candidate based on `ac564d56` passed 130 focused tests on local PostgreSQL. The owner approved production rollout after release checks. Render deploy `dep-dcfekcetlv9c73dalhhg` at `ac564d56` was live before rollout and is the rollback target.

Snapshot 2026-11-10. Older dated entries (OL-INC-01 incident, OL-01 verification matrix, OL-04-B, OL-12, OL-13 sprints) were removed from this file in the documentation cleanup; they remain in Git history of `Documents/Development/STATUS.md` at master `7afd6f68` and earlier.

## Tournament workspace (2026-12-11)

* Independent visual and workflow reviewers inspected the protected UAT workspace. The branch incorporates master through `d5992319` and preserves [the official OwnLobby YouTube link](https://www.youtube.com/@ownlobbygg). The follow-up gives early registration closure a review step, preserves header actions at scaled desktop widths, exposes the selected Settings category on narrow screens, and uses an accessible Freeze confirmation with accurate copy. [Draft PR #92](https://github.com/rkRashik/DeltaCrown/pull/92) tracks validation. The eFootball Solo 1v1 pilot remains NO-GO until owner acceptance and an actual in-game rehearsal.

* The owner reviewed Windows UAT and requested further refinement. The current work covers categorized settings, scoped saves, event-local scheduling, a searchable tournament switcher, lifecycle navigation, editor controls, a shared shell for event tools and separate participant and payment permissions. Public page configuration now uses the organizer theme. Versioned rulebooks use the shared editor and publishing updates the public rules. The pilot remains at the owner acceptance gate. Earlier candidate results below are historical.

* The 2026-12-11 release candidate refined the organizer theme, announcement feed, schedule controls, rewards preview and wizard. The wizard, TOC settings and Rules & Info sections share a rich-text editor. Event detail, spectator preview, registration and hub resources share server-rendered formatting. Check-in can be configured when creating a draft.
* Isolated candidate evidence includes 170 passing focused tests and an Edge rehearsal from wizard formatting through two TOC saves, spectator preview and public desktop and phone rendering. A generated Solo 1v1 bracket was also checked in both themes with a keyboard-focusable scroll area. The pilot can enter owner UAT. Actual in-game play and launch approval remain at the owner gate.
* OL-14 is on `feature/tournament-experience`, based on verified master `264b76d9` after PRs #86–#91 merged. The isolated review covers the organizer workspace, registration channels, creation, discovery and public event pages. See [handoff](HANDOFF.md) for the rehearsal.
* On 2026-12-11, the readiness pass covers the organizer's operational tabs, payment setup and authorized review, and both registration flows. Draft PR #92 records the current CI and baseline comparison.
* Browser checks used synthetic fixtures and loopback PostgreSQL. The populated overview made one initial TOC API request compared with three on master. No schema migration is part of OL-14.

## Tournament integrity and experience (2026-12-12)

* OL-15 has two draft PRs, neither merged nor deployed: [#95](https://github.com/rkRashik/DeltaCrown/pull/95) integrity fixes (wrong champion across solo id conventions, Battle Royale lobby constraint, Configure Groups, group standings 500, Swiss early finalization, double-elimination finalization guard, ambiguous-identity refusal through finalization, second-group-stage refusal, listing 500 with a prize pool, lost runner-up) and [#94](https://github.com/rkRashik/DeltaCrown/pull/94) experience work (shared bracket renderer with double-elimination lanes, Swiss boards, Battle Royale lobby results, mobile round chips, rebuilt Prizes and Participants tabs, server-driven registration entry with an enforced explicit waitlist (mobile app must send `join_waitlist`), next-step My matches and phone Match Lobby, Battle Royale lobbies, Game Passport and wizard UX, detail and hub Squad/Results clarity, neutral hub palette). **Merge #95 first.**
* Release closure (2026-12-12): independent-review blockers fixed on #94, integrity follow-ups on #95 (copied to #94), and a separate authorization hotfix, draft [#96](https://github.com/rkRashik/DeltaCrown/pull/96) (team invitation expiry). All three await independent verification and owner acceptance; nothing is merged or deployed.
* Evidence, the issue register and the format coverage are in [OL-15](BACKLOG.md#ol-15). The eFootball public pilot remains NO-GO until the owner repeats the rehearsal on the review links and plays a full bracket.

## Production (historical snapshot, 2026-11-10)

* LIVE on master `7afd6f68d37793a0ee376b3aaf4115c84230df88` (Render deploy `dep-dbpk6jbbc2fs73ae5m9g`, manual deploy, live 16:19 UTC 2026-11-10; verified read-only through the Render API). Auto-deploy is OFF.
* Rollback target: `044b9cfb836281868dd37d95c4e944babfcf1e4b` (PR #74, deploy `dep-dbop5b9srm7s73cma4c0`). No migrations, dependency or settings differences between the two. Procedure: [deployment.md](../../docs/operations/deployment.md#rollback).
* Live content: PRs #72-#76 and #78-#82 (#77 is the only one in that range not merged; branding/SEO, eFootball pilot readiness, release QA, Batch 0A route fixes, public UI/UX Sprint 1 Batches A-E including the login open-redirect and password-change 500 fixes).

## Community launch (historical development notes, 2026-12-08 to 2026-12-09)

* Program started on `feature/community-launch` from master `691f9ebd` (matches the 2026-12-08 audit; production reported on the same revision). Plan and checklists: [COMMUNITY_LAUNCH](COMMUNITY_LAUNCH.md); tasks CL-01 to CL-06 in [BACKLOG](BACKLOG.md#community-launch-cl).
* CL-01 (Sprint 1) code complete on the branch, not merged or deployed. The OTP brand-string baseline failure is fixed there.
* CL-02 (2026-12-09) in review as PR #87 (stacked on #86), not merged or deployed: Quick Join for every game (English, visual first, Google first with email-code fallback), combinable registration methods with a default Register action, Google Form CSV import with duplicate preview, Admin → Add player. Two additive migrations (join links, email-code login purpose).
* CL-03 (2026-12-09) in review as PR #88 (stacked on #87), not merged or deployed: in-game pools with a frozen draw, room IDs and private passwords with expiry warnings, in-game pair import, organizer results with penalties, walkover, DQ and third place, a player Play page, and a match-room switch. One additive migration (`0067`). Player profile history and win counts now find solo matches (they looked up Registration ids).
* CL-07 mobile sign-in UX in review on `feature/community-launch-auth-ux` (stacked on #88). Needs owner approval of ADR-019 (remembered sessions) before deploy. WhatsApp reverse verification, Cloud API feasibility and other mobile methods are being investigated separately by Codex and are not built here.
* Player stats were not being recorded from match results (dead handler); fixed in PR #88 with an idempotent projector. Migration `0067` review is in [BACKLOG](BACKLOG.md#cl-03).
* Duo, Quick Ops and the owner UAT environment are built (CL-04/05/06, branch `feature/community-launch-duo`, stacked on #89). The next gate is the owner's manual rehearsal: see `ops/uat/UAT_GUIDE.md`. Automated browser runs used Chromium emulation only; no physical device has been tested.
* WhatsApp sign-in requested (2026-12-09): not built; it needs the paid WhatsApp Business Platform and owner approval (proposed ADR-018).
* GitGuardian flags synthetic fixture passwords in PR #86/#87 (no real credentials). Fixtures now generate passwords; the owner marks the two incidents as false positives.
* Local verification runs only on the disposable test database (`ops/docker-compose.test.yml`, port 5433).

## Mobile discovery (2026-12-09)

* OL-10 review candidate developed on an isolated branch based on master `2d8fdbac` (Community Launch PR #90 merged). Production deployment status was outside this verification.
* Changelog: tournament discovery now shows compact Game and Status controls, tournament search and advanced filters above the feed. Arena, Teams Hub and Scouting Grounds use the same searchable game picker. Public tournament detail shows all available section controls without a horizontal rail.
* The public Community feed, Teams Directory, participant hub and site navigation were considered in the audit. The public Community feed and Teams Directory retain their existing controls. See [HANDOFF](HANDOFF.md) for device verification still needed.

## Open

* PR #77, wallet PIN (6-digit policy, verified changes, shared lockout): reviewed, mergeable, no migrations, **not live**. Residual wallet risk until it ships: withdrawal requests are reachable and processed by staff in the Django admin, so verify each request. The lockout in `withdraw_request` and `pin_verify` is not atomic even after #77 (follow-up needed). See [security.md](../../docs/operations/security.md#wallet-and-coins).
* Draft PR #47 (inactive QA I/O deadline contracts): not live, leave untouched.
* Fixed on the CL branch 2026-12-09 (PR #87): a duplicate Game Passport returned 500; it now returns 409. The six stale passport API tests follow the current contract.
* Quick Join accounts made by email code are renamed to the in-game name when the Game Passport is created (done in CL-05), so a public profile URL no longer carries an email prefix.
* Not verified at launch: a pre-deploy Supabase backup (confirm one exists), live Google OAuth callback and email delivery, Redis and memory behaviour under real traffic, real-device and non-Chromium QA.
* OL-13 formal launch acceptance and the OL-01 provider-side verification need owner evidence (see BACKLOG).

## Standing constraints

* Celery worker/beat OFF; scheduled work via the lifecycle cron endpoint. Render Free 512 MB.
* Supabase Data API stays disabled (OL-01). Direct Django PostgreSQL access is retained.
* Media: `OWNLOBBY_MEDIA_MODE` default `legacy`; do not switch modes or enable derivatives/CDN flags without an approved plan ([integrations.md](../../docs/operations/integrations.md#media-storage)).
* Known baseline test failures (identical on master): OTP brand-string test, notification nav-preview serialization (11), legacy template-existence tests, homepage-context-removal setup errors.
* Tailwind runtime script still loaded; removal needs a full visual pass.


ML-01 adds an explicit organizer review audit, cached Drive metadata and paged library queues. Production rollout requires migration 0073 first.
