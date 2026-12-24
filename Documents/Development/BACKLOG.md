# OwnLobby master backlog

Updated: 2026-11-07 (+06:00). This is the canonical task-state record. [STATUS](STATUS.md) supplies dated evidence provenance; [ROADMAP](BACKLOG.md) supplies milestone gates. All OL-01 through OL-13 IDs are permanent. None is DONE at initialization.

Owner for product/production decisions: repository owner. Implementers/reviewers are assigned when a task starts; none is implied by this list. OL-01 through OL-13 initially reference [Issue #37](https://github.com/rkRashik/DeltaCrown/issues/37); create narrower issues only when useful and authorized. Status vocabulary and completion workflow are in [README](README.md).

> **2026-11-10:** production is live on master `7afd6f68` (PRs #72-#82); rollback target `044b9cfb`. Task rows and evidence below are dated; where they say production is on `f1f8d185` or that master must not be deployed, that was true on its date and is superseded by [STATUS](STATUS.md). Statuses are not changed by this note: OL-13 launch acceptance and the OL-01 provider checks still need explicit owner evidence.

| ID | Task | Priority | Status | Main dependency / next action |
|---|---|---|---|---|
| [OL-INC-01](#ol-inc-01) | Navigation hang after release / incident verification | P0 | VERIFYING | One release branch; CI plus owner health/host/rollback and measured admission gates; no activation/deploy |
| [OL-01](#ol-01) | Supabase Data API security containment | P0 | VERIFYING | Bounded refusal/public smoke/direct DB/log review complete; provider-state and private-browser checks remain open before approved hardening |
| [OL-02](#ol-02) | Django secret-key warning and CI coverage | P0 | TODO | Safe warning diagnosis and current branch-coverage review |
| [OL-03](#ol-03) | Render stability, CPU and memory investigation | P1 | IN_PROGRESS | OL-INC-01 now records a confirmed restart and locally reproduced shared ASGI stall; production wait attribution remains open |
| [OL-04](#ol-04) | Homepage, database and Redis performance | P1 | VERIFYING | PR #41 merged/deployed, then owner rolled back; no direct homepage regression proven; incident gate blocks redeployment |
| [OL-05](#ol-05) | Public image and private media delivery audit | P1 | TODO | OL-01 verification priority; permission-safe delivery measurements |
| [OL-06](#ol-06) | Cloudflare R2 feasibility, cost and quota safeguards | P2 | DEFERRED | OL-05 measurements; compare retaining current providers |
| [OL-07](#ol-07) | Approved media delivery optimization | P1 | BLOCKED | OL-05 and owner-selected design; OL-06 only if migration considered |
| [OL-08](#ol-08) | Background jobs, scheduling and Celery alternatives | P1 | TODO | OL-03 capacity baseline; inventory while Celery stays OFF |
| [OL-09](#ol-09) | eFootball end-to-end tournament workflow QA | P1 | TODO | Isolated QA; OL-08 for async acceptance; security gates before live pilot |
| [OL-10](#ol-10) | Mobile UX and accessibility | P1 | TODO | Representative supported workflows and device matrix |
| [OL-11](#ol-11) | OwnLobby rebranding completion | P1 | TODO | Approved assets, preserved identifiers and source/browser audit |
| [OL-12](#ol-12) | Technical SEO and Google indexing | P1 | TODO | OL-11/public-page readiness and owner Search Console access |
| [OL-13](#ol-13) | Production/public launch acceptance | P1 | BLOCKED | Required OL-01 through OL-12 gates; optional R2 is not mandatory |
| [OL-14](#ol-14) | Tournament experience and organizer workspace | P1 | IN PROGRESS | Complete refinement and rehearse the pilot before owner acceptance |
| [OL-16](#ol-16) | Tournament Experience 2.0, Phases 1–5 | P1 | IN REVIEW | Consolidated owner review of entry, rewards and the player Hub |
| [INC-02](#incident-inc-02-and-tournament-audit-ta) | Upstash Redis quota outage: site down 2026-12-23 | P0 | MITIGATED | Running on process memory since 2026-12-24 03:18 UTC; follow-ups F1 to F4 |
| [TA](#incident-inc-02-and-tournament-audit-ta) | Tournament audit 2026-12-24: bracket, stages, names and format gaps | P2 | IN PROGRESS | TA-01 to TA-04 merged (#165); TA-05 to TA-08, TA-10 and TA-11 done (PR #168); next TA-12, TA-13 (owner), then P3 |
| [TUI](#tournament-interface-redesign-tui) | Tournament interface redesign: Hub, Detail, Match Center, Arena | P1 | IN PROGRESS | Build all work packages on `feat/tournament-ui-redesign`, test, then owner review; no deploy while a live event runs |
| [ISO-01..SEC-06](RELIABILITY_PROGRAM.md) | Zero-cost reliability, isolation, egress, bot and security hardening program | P0 | IN REVIEW | ISO-01 database/integration isolation is the first review PR; provider evidence CHK-1..8 pending; no deploy without owner approval |

## OL-INC-01

- **Release preparation, 2026-11-07 +06:00 / VERIFYING:** [Draft release #48](https://github.com/rkRashik/DeltaCrown/pull/48), one branch `release/ownlobby-stability-20261106`, reuses #46, excludes inactive #47 helpers, and adds explicit WS configuration, saturation readiness, cache-independent DB sessions and a v3 legacy-processor bypass. Code `0c38eefc` passes [27 focused tests/version on Linux 3.11.9/3.12](https://github.com/rkRashik/DeltaCrown/actions/runs/42279623098) and [Linux release smoke](https://github.com/rkRashik/DeltaCrown/actions/runs/42279623093). No production values/activation selected. [STATUS and consolidated owner actions](STATUS.md) supersede older next actions below. Acceptance still requires actual HTTP health configuration, confirmed host window/retained rollback, evidence-backed admission/budgets and authorized synthetic private-media/browser verification. No production improvement is claimed; original incident attribution remains unproven.

**Production navigation hang and failed release acceptance — P0 / VERIFYING**

- **A11B-1 / VERIFYING, QA acceptance PASS (2026-11-06 20:58 +06:00):** [Draft #46](https://github.com/rkRashik/DeltaCrown/pull/46) stacks on unchanged #45 `49a8a49f`. [One Linux matrix](https://github.com/rkRashik/DeltaCrown/actions/runs/42237893242) tested `837941b2`: 23 tests plus pinned installation/pip check PASS on Python 3.11.9/3.12. Independent WS admission retains pending/accepted slots until application and real protocol ownership end. Synthetic HTTP C=2 stayed TCP/loop-responsive while rejecting health with 503; finite work recovered to 200 without recovery action. Graceful zero-resource and blocked-incomplete/forced-termination controls pass. No-progress observations do not prove permanent blockage; runner lag is not a Render capacity measurement. Next: owner review, then separately approved A11B-2 effective I/O bounds; provider health/recovery contract, measured Render capacity and staging remain activation blockers. No production limits/configuration/activation; #43/#44/#45/master preserved.

- Scope: diagnostic work completed; production causal proof/remediation acceptance remains open. [Dated evidence, timeline, alternatives and isolated results](STATUS.md) are canonical. Existing OL-01 through OL-13 IDs remain unchanged.
- Confirmed: PR #41 merged as `7e07d683`; deployment succeeded at 06:27:20 +06:00 on 2026-10-30. A `/teams/` task shutdown warning preceded a port timeout/restart. Same release resumed listening and rendered the homepage before owner rollback to `f1f8d185` completed at 06:42:19. Owner reports HTML had hung and navigation recovered after rollback.
- Diagnosis: moderate-confidence production hypothesis of cancellation-triggered ASGI loop blockage; source and isolated Daphne/SQL tests reproduce the shared mechanism in both releases. Ordinary navigation controls passed. No production thread stack, DB/pooler wait, Redis latency or browser trace identifies the original wait. No PR #41-specific correction is established.
- **Evening recurrence (2026-10-30):** the rolled-back `f1f8d185` production release itself experienced multiple cross-route Daphne application shutdown-timeout warnings around 19:51 +06:00 and a Render port-10000 timeout at 19:56:15, recovering at 19:56:58. This is a separate confirmed production incident; see the [STATUS evidence addendum](STATUS.md). It strengthens the need for shared cancellation remediation, without establishing exact production thread causality. Do not deploy master.
- Relevant paths: [startup](../../start.sh), [ASGI](../../deltacrown/asgi.py), [teams view](../../apps/organizations/views/hub.py), [settings](../../deltacrown/settings.py), [requirements](../../requirements-prod.txt), [reminder thread](../../apps/tournaments/scheduling/inprocess_match_reminders.py). No application/dependency change was made by this incident investigation.
- **OL-INC-01-A / A9 — VERIFYING, inactive review candidate (2026-11-06):** branch `candidate/ol-inc-01-a9-inactive` starts at current remote master `bec5a17b`. Extract only matching asgiref 3.12.1 pins, the unwired HTTP lifecycle module and six finite stdlib regression tests. Daphne stays 4.2.3; no activation flag, ASGI import/wiring, coordinator or production bounds are added. [PR #43](https://github.com/rkRashik/DeltaCrown/pull/43) remains the separate Draft research record at `90b5a985`.
- Evidence: focused Windows Python 3.13.15 contracts PASS; production-requirements dry-run resolution and existing-environment `pip check` PASS; disposable asgiref install/module import PASS without loading Django. These are not a fresh Linux/full application suite. Historical real-stack finite cleanup [CI #78](https://github.com/rkRashik/DeltaCrown/actions/runs/42165080325) and missing-task shutdown diagnosis [CI #80](https://github.com/rkRashik/DeltaCrown/actions/runs/42180590194) remain research evidence, not production acceptance.
- **Next / A10–A12 release blockers:** review application-task ownership/shutdown and permanently blocked-work recovery; approve execution/acquisition/I/O and admission/health bounds; prove isolated staging, required Linux/security/functional gates and owner release approval. Detailed later-phase scopes/values are not approved by A9. Keep the wrapper inactive and master undeployed.
- Acceptance: Linux/Python 3.11 and production-pinned framework parity; synthetic PostgreSQL connected/disconnected controls; unrelated requests remain responsive during slow work; bounded loop lag, thread/connection cleanup and RSS; existing auth/homepage/private-media/WebSocket/security suites and actual CI run on the reviewed SHA. Then separately approve candidate deployment and bounded owner/browser/health verification. Exact proposed budgets and instrumentation are in STATUS. No production data or raw diagnostic evidence in public Git.
- Rollback: future change must record its exact commit/artifact and restore the reviewed dependency pins if needed. No DB migration/cache flush/media/secret change. Known-good live artifact `f1f8d185` remains available but also contains the reproduced shared risk. No deployment/rollback is authorized here.

## OL-01

**Supabase Data API security containment — P0 / VERIFYING**

- Objective: close the sanitized authorization risk without breaking Django or private Storage access.
- Current state: owner reports containment configuration applied on 2026-10-29: Overview shows Enable Data API OFF; Settings shows Data API disabled. At 23:12 +06:00 that day, the approved zero-row request was denied with HTTP 503 for both existing enabled legacy-anonymous and publishable credentials. The category is PostgREST connection/schema-cache failure, not missing/invalid credentials or an explicit disabled-state response. This proves refusal at the observation time, not its cause or permanent containment. Six public routes, two approved public images and a constant-only direct DB check passed. Owner-confirmed Render workspace enabled bounded log review at 23:47-23:49: no error-level, targeted DB/API failure or selected 5xx request entries returned for the recorded window. Provider-state reinspection, authenticated/private-media checks and permanent hardening remain open. Sensitive-data extraction/exploitation has not been established.
- Dependencies: owner-controlled private evidence, owner browser checks and separate hardening approval. Render workspace confirmation and scoped log review are complete. No dependency on documentation polish or R2.
- Relevant code: [Django settings](../../deltacrown/settings.py), [media configuration](../../apps/common/media/configuration.py), [governed media tests](../../apps/common/tests/test_governed_media.py). No sensitive endpoint/table inventory belongs in this public document.
- References/evidence: Issue #37; owner-held OL-01 audit/dashboard attestation dated 2026-10-29; [verification matrix](STATUS.md). Private evidence URL not supplied. Application source baseline is `f1f8d185`; synchronized master is `e1ef7372`. Prior source inspection found no required database Data API consumer.
- Acceptance: independently record API denial and approved compatibility checks without sensitive-row extraction; keep Data API disabled; review and separately authorize permanent least-privilege/future-object hardening and rollback; verify the approved change and non-regression before DONE.
- Next action: obtain current provider-state confirmation and owner-driven existing-account/private-file browser checks. Then review the proposal below for separate approval. Keep Data API disabled; no RLS/grant changes or production writes are authorized by this verification task.

### OL-01 permanent hardening proposal (not executed)

1. Privately capture exact object/default ACLs, ownership, memberships, actual application/migration roles and legitimate consumers. Keep sensitive object inventories and rollback SQL outside public Git. Reuse the earlier audit; recheck only metadata needed for the approved change.
2. Remove only unnecessary `anon`/`authenticated` privileges on explicitly reviewed application tables, including unused non-DML privileges where applicable. Do not blanket-revoke schema access, service-role privileges or provider-managed permissions.
3. Review associated sequence `USAGE`, `SELECT` and `UPDATE` independently; remove unused API-role access while preserving application inserts and migrations. Table revocation alone does not address sequences.
4. Correct future-object default privileges for each actual application object-creator/migration role. Review inherited/`PUBLIC` access and future function execution as relevant; schema-local defaults do not override every global default. Defaults do not fix existing objects; changing one creator does not cover other creators.
5. Preserve Django application/migrator access and required Storage/Auth service roles. Provider-managed roles, including `supabase_admin`, require a separate review boundary; do not alter their memberships/defaults indiscriminately. No identity migration, blanket RLS script, FORCE RLS or provider-schema change is proposed.
6. Prepare a scoped versioned change only after approval. In disposable staging, verify application reads/writes, sequence-backed inserts, migration-created objects/default ACLs, legitimate service access and API-role denial with synthetic fixtures. Keep production Data API disabled; never re-enable it for tests. Production acceptance uses approved metadata and bounded non-sensitive checks, not modification probes.
7. Prepare exact forward/rollback statements and transaction boundaries from the private ACL snapshot. Restore only changed ACL/default entries on rollback, never broad GRANT ALL, real data or unsafe API exposure. Keep containment disabled and reverify compatibility. No production SQL or configuration change was made by this task.

## OL-02

**Django secret-key warning and CI coverage — P0 / TODO**

- Objective: establish the actual cause/disposition of the reported Django signing-key warning and ensure required tests run for new work.
- Dependencies: private configuration access under an approved diagnostic scope; owner approval for any key change. Coordinate with OL-01 without delaying containment verification.
- Relevant code: [settings](../../deltacrown/settings.py), [Render build](../../render_build.sh), [Linux QA workflow](../../.github/workflows/ownlobby-linux-smoke.yml), [release tests](../../apps/common/tests/test_release_readiness.py).
- References/evidence: Issue #37 reports `security.W009` after the 2026-10-28 deployment; key presence is not strength verification. Source shows the Linux smoke job is restricted to named PR branches, so a skipped job is not coverage.
- Acceptance: diagnose without revealing key values; document result and required action. If rotation is necessary, separately approve staged compatibility/rollback with sessions, reset tokens and any supported fallback behavior tested. Required CI must execute for the reviewed branch/SHA, with baseline failures/skips explicit.
- Diagnosis (2026-11-08, non-disclosing): Render build logs for the 2026-11-06 and 2026-11-08 deploys show `security.W009` as the **only** `security.*` warning from `check --deploy` (which runs in `render_build.sh` with the service environment, `--fail-level ERROR`, so it never failed the build). Settings refuse to start without `DJANGO_SECRET_KEY` outside DEBUG, so a key is set and it fails Django's strength heuristic (under 50 characters, under 5 unique characters, or `django-insecure-` prefix; which one is not determinable without reading the value, which was not done). Build and runtime read the same service variable. Classification: **strength requirement NOT met; runtime not directly verifiable**. Treat as a real P0 weakness pending owner action. Key value never read, logged or hashed.
- CI: the smoke workflow already runs on every PR to master and uses a strong synthetic key, but it never executed `check --deploy`, so W009 and the other deploy security checks had no CI coverage. Added a smoke step running `check --deploy --tag security --fail-level WARNING` with the production settings module and the synthetic key (passes with it; fails with a short key). This guards code and the CI key only, not the Render value.
- Rotation risks (owner approval required; nothing changed): (1) every session, password-reset link and signed cookie becomes invalid, so users are signed out; (2) the SimpleJWT `SIGNING_KEY` follows `SECRET_KEY`, so issued tokens stop validating; (3) `EncryptedTextField` (OAuth access/refresh tokens in `apps/user_profile/models/oauth.py`) derives its Fernet key from `SECRET_KEY` unless `FIELD_ENCRYPTION_KEY` is set, and `from_db_value` returns the stored text unchanged when decryption fails, so a rotation would silently expose ciphertext as token values. Required order: first set `FIELD_ENCRYPTION_KEY` to the key currently derived (or re-encrypt/clear the stored tokens), then rotate `DJANGO_SECRET_KEY` and keep the old value in Django's `SECRET_KEY_FALLBACKS` (not configured today; needs a small settings change) so existing sessions and reset links survive. Test on staging and have a rollback value ready.
- Next action: rotation-readiness (merged, OL-02B) plus the editor-image URL re-signing command `resign_editor_image_urls` (OL-02C, Draft PR) and the eight-step [signing-key rotation runbook](../../docs/runbooks/signing-key-rotation.md). Production is unchanged and runs an older release. The owner decides on the staged rotation; the command must first be deployed (Step 1) and its dry-run counts reviewed. No blind rotation or warning suppression.

## OL-03

**Render stability, CPU and memory investigation — P1 / IN_PROGRESS**

- Objective: determine current errors, cold-start behavior, CPU/RSS peaks and request/concurrency limits before claiming a hosting failure or buying capacity.
- Dependencies: authorized read-only Render metrics/config scope; OL-01 takes priority.
- Relevant code: [actual configured start script](../../start.sh), [process supervision](../../scripts/render_processes.py), [ASGI](../../deltacrown/asgi.py), [Render blueprint](../../render.yaml).
- References/evidence: [OL-03/04-A report](STATUS.md), reviewed 2026-10-30: live application `f1f8d185`, Free Singapore, one instance, Celery OFF. The 29 October 12:00-18:00 UTC series shows 312.4 MiB sampled memory peak / 512 MiB, and no returned CPU sample near the 0.15-core limit. No matching error/timeout entries or events within that window; two earlier health failures remain historical. Short spikes and request concurrency are not measured. PR #31 addressed media buffering, not all resource problems.
- Acceptance: record actual deployed SHA/plan, observation window, load profile, restart/error/latency/CPU/RSS findings and bottleneck hypothesis; define safe budgets and a reversible proposal. No load test on production without scope approval; no paid upgrade assumed.
- Next action: prioritize [OL-INC-01](#ol-inc-01) and its proposed cancellation correction. Its new incident window has a confirmed restart, near-idle CPU during the stall and no sampled OOM; it does not invalidate the earlier window's measurements. Do not raise worker/thread counts or buy capacity based only on sampled headroom.

## OL-04

**Homepage, database and Redis performance — P1 / VERIFYING**

- Objective: reduce measured page-generation latency while preserving personalized/private responses.
- Dependencies: OL-03 baseline and an approved measurement/optimization scope.
- Relevant code: [homepage views](../../apps/siteui/views.py), [hero](../../apps/siteui/homepage_hero.py), [phase timing tests](../../apps/siteui/tests/test_homepage_phase_timing.py), [settings/cache configuration](../../deltacrown/settings.py).
- References/evidence: historical [OL-03/04-A](STATUS.md) confirms redundant view/render builders and navbar false-cache behavior. Recomputed slow-only medians: context 1938 ms (23), extras 2383 ms (18), render 1787 ms (39), hero 919 ms (1). Synthetic fake-cursor guest cold/warm dispatch counts were 71/1; authenticated warm 24. These are not production query counts or SQL execution times. Seven mocked tests passed; production Redis RTT/hit rates, SQL plans/time and request percentiles remain unknown. That diagnostic task implemented no improvement.
- Acceptance: isolate query counts/DB time, eager/N+1 reads, cache misses and template work; agree numerical budgets; compare cold/warm p50/p95 against baseline under the same profile; prove guest/user isolation and fallback behavior. No shared caching of personalized HTML.
- **OL-04-B, owner-authorized implementation:** [PR #41](https://github.com/rkRashik/DeltaCrown/pull/41), baseline master `f6a27d7c` (PR #40 confirmed merged). The view now starts a fresh request-local dictionary and skips the legacy import/builder; extras, sections, hero, presentation, SEO and `never_cache` remain. Legacy CMS/helper/admin and common context processor remain. Its first-read singleton initialization is obsolete CMS setup, with no required active-template or permission dependency found.
- Verification: **161 local tests PASS**, including six new PostgreSQL tests and existing hero/presentation/telemetry/cache/governed-media/hybrid/private-profile suites. Populated cold requests save 16 queries for each of five roles; empty guest saves 14. Warm counts match, full synthetic HTML matches, and shared extras objects remain unmodified. SQL/phase observations and limits are in [STATUS](STATUS.md). A stale pre-existing empty-copy assertion also failed with the original view; its expectation now matches current desktop/mobile templates. **Linux run #61 PASS** at code head `c1c6325d`, including 114 homepage tests; final PR-head check remains visible on PR #41.
- CI correction is separate commit `a9a87bc6`: remove the named-branch job allowlist while retaining the master-target PR trigger, isolated PostgreSQL/service guards and existing security suites. Skipped runs are not PASS; signing-key disposition under OL-02 remains unverified.
- Release disposition: PR #41 merged as `7e07d6835f92a39a7cc4fb9ef3666f008a241b12`, deployed, then owner rolled back production to `f1f8d185` after navigation hangs. Final pre-merge run #62 passed at `c781e88a`; it did not cover the newly identified cancellation scenario. Master still contains the optimization. No production benefit or direct homepage regression is established.
- Next action: resolve [OL-INC-01](#ol-inc-01) review/release gates before any redeployment. Legacy processor retirement and extras consolidation remain separate later opportunities; OL-01 gates remain independent.
- Rollback options require explicit review/approval: revert test follow-up `c1c6325dbf5384d4baf51e021cd1960c33a1da39`, then application/test commit `cb2a3185007185f1f9c6987fa105d75f05156660`; alternatively review a mainline revert of merge `7e07d6835f92a39a7cc4fb9ef3666f008a241b12`. Keep the independently useful CI trigger correction where possible. No DB migration, cache deletion/Redis reset, media/secret or worker configuration change is required. No revert was performed by OL-INC-01.

## OL-05

**Public image and private media delivery audit — P1 / TODO**

- Objective: explain slow images while preserving every private/conditional delivery boundary.
- Dependencies: approved read-only scope; OL-01 verification priority; OL-03/04 coordinate HTML-versus-image measurements.
- Relevant code: [media views](../../apps/common/media/views.py), [storage](../../apps/common/media/storage.py), [media policy](../../apps/common/media/policy.py), [media architecture history](../../docs/operations/integrations.md#media-storage).
- References/evidence: [PR #31](https://github.com/rkRashik/DeltaCrown/pull/31) adds bounded streaming; Issue #37 records earlier private-media checks and slow-image concerns. Neither establishes the complete image root cause or current privacy state.
- Acceptance: classify approved public artwork separately from confidential/conditional files; measure dimensions, bytes, TTFB/transfer, cache headers and repeat views with approved assets; document authorization and raw-access denial through safe synthetic checks; compare candidate fixes and rollback without publishing private inventories.
- Next action: audit only approved public assets/synthetic private fixtures; present a measured delivery recommendation. No copies, deletion or policy changes.

## OL-06

**Cloudflare R2 feasibility, cost and quota safeguards — P2 / DEFERRED**

- Objective: determine whether R2 improves cost/performance over existing Supabase/Cloudinary within owner constraints; retaining current providers is a valid outcome.
- Dependencies: OL-05 findings and current owner-approved usage/budget assumptions. No migration approval exists.
- Relevant references: [media architecture](../../docs/operations/integrations.md#media-storage), [storage configuration](../../apps/common/media/configuration.py), Issue #37. Historic pricing is not a current quote.
- Evidence: owner requires free/very low cost and avoidance of additional storage charges; no measured provider comparison or validated quota implementation yet.
- Acceptance: verify current provider pricing/entitlements; model storage, request classes, ongoing billing, backups, duplicates, growth and transfer; design warnings near 8 GB and 9 GB plus blocking safely below the applicable allowance; define units, concurrent upload reservations, reconciliation, failure/abuse behavior and owner recovery. State absence of a provider-enforced hard cap and residual billing risk; never claim warnings guarantee zero spend.
- Next action: after higher-priority blockers, prepare a dated comparison and quota design for owner decision. No account purchase, upload migration or automatic media deletion.

## OL-07

**Approved media delivery optimization — P1 / BLOCKED**

- Objective: implement only the selected, measured delivery improvement.
- Dependencies/blocker: OL-05 evidence and owner approval of a concrete design; OL-06 required only if choosing R2. Existing-provider optimization is allowed as a proposal.
- Relevant code: [media package](../../apps/common/media/), [game assets](../../apps/games/), [templates](../../templates/).
- References/evidence: Issue #37 and PR #31; no new optimization design or cutover approved by OL-DOC-01.
- Acceptance: approved public-only derivatives/cache policy, private denial and record authorization unchanged; measurable first/repeat-view improvement; bounded resource/cost use; verified rollback preserving originals/references. No source deletion or private publication without explicit separate safety review/approval.
- Next action: turn OL-05 recommendation into a scoped implementation/acceptance/rollback plan and request the concrete approval.

## OL-08

**Background jobs, scheduling and Celery alternatives — P1 / TODO**

- Objective: make required lifecycle, notification and other async work reliable within capacity/budget.
- Dependencies: OL-03 resource evidence; owner architecture/cost approval before activation.
- Relevant code: [Celery configuration](../../deltacrown/celery.py), [tournament operations tasks](../../apps/tournament_ops/tasks/), [notification tasks](../../apps/notifications/tasks.py), [start script](../../bin/start_render.sh).
- References/evidence: Issue #37 reports Celery OFF and a successful five-minute authenticated lifecycle cron; [launch handoff](../../docs/operations/deployment.md) contains historical job work, not permission to activate it.
- Acceptance: inventory job producers/consumers and actual triggers; document missed/duplicate/retry semantics, timeouts, idempotency, after-commit dispatch, backlog monitoring and shutdown; compare separate worker/scheduler/other queue options and costs; test the selected design in isolation before approved production rollout.
- Next action: map required launch jobs and gaps while leaving Celery OFF. A cron HTTP success alone cannot close this task.

## OL-09

**eFootball end-to-end tournament workflow QA — P1 / TODO**

- Objective: prove the supported solo/team and organizer journey through tournament completion.
- Dependencies: isolated disposable QA, explicit game/format acceptance matrix and OL-08 for queued outcomes; OL-01/02 before any separately approved live pilot.
- Relevant code: [tournament services](../../apps/tournaments/services/), [TOC](../../apps/tournaments/api/toc/), [registration tests](../../apps/tournaments/tests/test_registration_dc_payment.py), [lifecycle regression](../../apps/tournaments/tests/test_toc_lifecycle_stepper.py).
- References/evidence: PR #36/Issue #37 report selected synthetic registration/bracket/result/notification tests; current master includes lifecycle completion corrections. Full eFootball end-to-end acceptance and latest-commit test execution remain unverified here.
- Acceptance: create/configure/publish, eligibility/entry, synthetic payment review, check-in, seeding/stages/brackets, match/lobby/result/evidence/dispute, advancement/completion and notifications; include wrong-role, duplicate/retry, cancellation and stale-state cases. Assert no duplicate financial effects and no private leakage.
- Next action: define fixtures/roles/formats and run isolated QA. No fake production tournament/payment or real-user manipulation.

## OL-10

**Mobile UX and accessibility — P1 / TODO**

- Objective: complete usable supported journeys across desktop, tablet and mobile.
- Dependencies: OL-09 workflow matrix; settings specification before any separately authorized settings redesign.
- Relevant code: [tournament detail](../../templates/tournaments/detailPages/detail.html), [settings template](../../templates/user_profile/profile/settings_control_deck.html), [static assets](../../static/).
- References/evidence: latest master includes mobile rich-text correction; [readiness report](../../docs/operations/deployment.md) retains earlier findings/fixes. No current comprehensive viewport or assistive-technology PASS.
- Acceptance: record tested widths/devices/browsers; no horizontal overflow; complete navigation, forms, validation/errors, modals, keyboard/focus/labels/contrast/reduced-motion checks; preserve save, CSRF, AJAX and passport contracts. Proposed accessibility target is in PRD, not a certification claim.
- Discovery refinement (2026-12-09): tournament Game, Status, search and advanced filters are ready for isolated review. The mobile sheet also covers Arena, Teams Hub and Scouting Grounds (teams and players). Public tournament sections now fit without sideways navigation. See [STATUS](STATUS.md#mobile-discovery-2026-12-09) for the scope and remaining device checks.
- Next action: review the discovery changes and verify them on physical iOS and Android devices. The broader OL-10 accessibility and registration journey matrix remains open.

## OL-11

**OwnLobby rebranding completion — P1 / TODO**

- Objective: finish public-facing identity consistently without renaming technical contracts or stored history.
- Dependencies: approved asset provenance and OL-10 representative review.
- Relevant code: [branding module](../../deltacrown/branding.py), [approved assets](../../branding/approved-assets.json), [verification script](../../scripts/verify_ownlobby.py), rebrand history (Git).
- References/evidence: prior rebrand implementation/report and current master pass-logo fix; no new full asset/browser verification in OL-DOC-01.
- Acceptance: review shared/standalone pages, emails and future generated outputs; validate approved asset hashes and terminology; classify intentional technical/historical DeltaCrown references rather than blanket replacement. Provider branding/social ownership actions require owner evidence.
- Next action: refresh the display-reference/asset/browser checklist and identify remaining authored UI inconsistencies.

## OL-12

**Technical SEO and Google indexing — P1 / TODO**

- Objective: verify accurate discoverability of eligible public pages without indexing private content.
- Dependencies: public-page readiness/OL-11, current canonical configuration and owner-controlled Search Console access. Security/privacy gates remain prerequisites to promotion.
- Relevant code: [SEO policy](../../apps/common/seo.py), [robots/sitemaps](../../apps/common/seo_views.py), [domain and SEO notes](../../docs/operations/deployment.md#domain-and-seo), [domain and SEO notes](../../docs/operations/deployment.md#domain-and-seo).
- References/evidence: SEO source exists; Issue #37 records a canonical-origin update. Current indexing, sitemap submission, Search Console verification and search-selected canonical state remain unverified.
- Acceptance: verify canonical/query/noindex/redirect/JSON-LD and sitemap eligibility; private/error pages excluded; owner confirms property verification/submission and records indexing observations. Do not promise rankings or completion solely from sitemap availability.
- Next action: review source and safe public metadata, then obtain owner Search Console status. No DNS/callback/redirect changes by default.

## OL-13

**Production/public launch acceptance — P1 / BLOCKED**

- Objective: record an explicit owner go/no-go for a defined supported launch scope.
- Dependencies/blockers: OL-01/02 security; required reliability/performance/media/job gates from OL-03/04/05/07/08; workflow/mobile/brand/SEO acceptance from OL-09/10/11/12. OL-06 migration is optional, not an artificial blocker. Required open items must be resolved or explicitly dispositioned by the owner; no silent risk acceptance.
- Relevant references: [features](../../docs/guides/features.md), [readiness history](../../docs/operations/deployment.md), [runbook index](../../docs/runbooks/README.md), Issue #37.
- Evidence: historical selected CI/live-route checks and owner Google/reset confirmation exist. Fresh signup/OTP, external non-allowlisted Google sign-in, current deployment/resource behavior, full supported journeys and independent recovery acceptance are incomplete here.
- Acceptance: exact release SHA/environment; required CI and isolated journeys pass; approved real signup/provider verification; private access and media boundaries remain intact; measured performance/cost budgets and recovery evidence; monitoring/rollback ownership; owner records scope and release decision separately from technical tests.
- Next action: maintain a release gate matrix as upstream tasks close. Do not infer approval from a healthy homepage or a merged documentation PR.

## OL-14

**Tournament experience and organizer workspace — P1 / IN PROGRESS**

- Priorities are organizer authorization coverage, unified workspace navigation, participant review, game-specific settings, and the final pilot journey. Wider platform issues go into the backlog. Platform administration redesign is a separate phase.
- Scope covers discovery, creation, public event presentation, registration channels and the organizer workspace. The branch uses the existing enrollment and competition services.
- Acceptance follows the local [tournament rehearsal](../../ops/uat/UAT_GUIDE.md). Review both organizer themes and the rich-text round trip before rehearsing eFootball Solo 1v1. Draft PR #92 tracks final-commit checks. The existing group-stage progression, round-robin finalization and awards failures remain open for their affected formats and configurations.
- Independent critique follow-ups beyond the acceptance fixes include keyboard search recovery, consistent phone navigation across task routes, action feedback and heading hierarchy. Additional game profiles and legacy formats require separate validation. Owner acceptance and actual in-game play gate the eFootball Solo 1v1 pilot.
- Production changes require separate owner approval.

## OL-16

Independent review follow-up covers the broadcast URL contract, completed-state standings, portrait fallbacks, scheduler controls and a fresh LAN rehearsal.

**Tournament Experience 2.0, Phases 1–5**

- Featured tournament cards link to the public event. The separate action follows the viewer's registration or organizer status. Solo capacity is labeled Players.
- Detail and Hub share configured placement rewards and special awards. Published results and participant claims display from existing result and claim records.
- Review branch `feature/tournament-experience-v2` started from fetched master `c04b15a0`, including CL-08 and the merged OL-15 tournament work.
- [Draft PR #107](https://github.com/rkRashik/DeltaCrown/pull/107) tracks owner review. Local PostgreSQL verification passed 140 tests with one optional parser check skipped. Chromium covered the seven requested widths and a synthetic prize claim. Opening Hub Prizes used one rewards request in the candidate and four in the baseline fixture.
- The owner provisionally accepted Phases 1–2 and authorized the state-aware Hub, mobile-first Hub redesign and consolidated local QA. The Hub now shows the viewer's next action, confirmed entries, published milestones and existing announcement and match updates. Sharing uses public tournament and registration routes.
- The local review page groups entry and reward previews, signup and check-in, match and completion states, the organizer view and all supported competition formats. Synthetic fixtures and screenshot comparisons are kept in local artifacts.
- Final local QA passed 182 PostgreSQL tests with one optional parser test skipped. Chromium covered seven widths, 19 additional lifecycle and format cases, and live local check-in, match access and rewards consistency. Real Google provider sign-in and physical devices remain for owner review.
- Owner visual feedback prompted an editorial redesign of the Overview, Match Lobby and shared rewards, documented in [DESIGN.md](../../DESIGN.md). The integrated branch includes the username policy from PR #108.
- The match follow-up preserves `2f7ba5c4` and carries a common fixture presentation from the mobile lobby into the Match Room. Progress, room credentials and result actions are easier to find. Live alerts leave the current tab open.
- Owner approval gates merge and production release.

The owner rejected the first full rehearsal. Active work proceeds in dependency order: integrity, participant Hub and public Detail, broadcast draw, scheduling, Match Room, organizer operations and completion, then integrated verification. The local OL-R01–OL-R18 register maps each rehearsal finding to an acceptance test. Keep the archive and original rehearsal data private and use a disposable copy for destructive verification.

## OL-15

**Tournament integrity and experience — P0 / IN REVIEW (draft PRs #95 integrity, #94 experience; merge #95 first)**

- Integrity (#95), each with a regression test: OL-001 wrong champion across solo id conventions (registration id vs user id), now with a strict resolver that refuses an ambiguous identity instead of picking a winner; OL-002 Battle Royale lobby completes against the real `chk_match_completed_has_winner` constraint (winner best placed, loser worst placed; constraint untouched); OL-003 Configure Groups crash; OL-004 group standings 500; OL-005 Swiss finalized after round 1 and post-finalization force-complete between stages; OL-006 listing 500 once a completed tournament had a prize pool; OL-007 lost runner-up; OL-008 concurrent finalization; OL-009 failing knockout transition logged for league and lobby results; OL-010 hub group standings re-sorted and renumbered the persisted ranks; double-elimination finalization guard (grand final must be played, the reset only once the lower-bracket finalist wins it; found through the parent link so generated and hand-built brackets both finalize); team registrations no longer raise a swallowed activity-feed error (no user to record).
- Registration entry (#94): one server-driven decision for every route (detail and discovery CTAs, direct `/register/`, wizard GET/POST, draft save/get). Draft events are 404 for players; closed, not-open, live, completed and cancelled show "Registration Unavailable" with the reason and create nothing on POST. Capacity is rechecked at submission under the tournament lock; a full event is never waitlisted implicitly (the wizard ends in "Join Waitlist" with an explicit confirmation, and a mid-flow fill-up re-renders with a warning). A full waitlist (`max_waitlist_size` > 0) refuses further entries. Quick Join refuses outside the registration window and says plainly when it will waitlist.
- Waitlist policy (#94, no migration): the model has `max_waitlist_size` (0 = unlimited per its help text) and no separate on/off field, so existing events keep today's behaviour and none is silently enabled. Enforced in `register_participant`: a full event never takes a registration, a waitlist entry needs explicit `waitlist=True` (wizard acknowledgement `waitlist_ack`, Quick Join and organizer add pass it, mobile API `join_waitlist`; without it the service raises `waitlist_confirmation_required`), a positive cap is a hard maximum, 0 is an unlimited waitlist that still never seats more than capacity, nothing is queued once the event is live, closed or completed, and promotion fills exactly one seat per freed seat. Web and mobile read 0 the same way (unlimited). A full event answers the mobile app with 409 and eligibility `waitlist_available` instead of queueing: **the app must send `join_waitlist`**. A waitlisted entry reports status `waitlisted` with its position and is never asked to pay before promotion. Quick Join and the Duo invite queue nobody unless the waitlist wording was on the page they submitted. `waitlist_auto_promote` is not read by any code (promotion is always automatic and organizer-driven), so the TOC checkbox was replaced with a static note. Tests: `test_waitlist_policy.py` (13: boundaries, duplicates, a four-thread race at capacity 1, mobile, Quick Join). Decision still open: an explicit enable field (needs a migration) to tell "waitlist disabled" from "unlimited".
- Wizard and Game Passport (#94): initials instead of ellipsis-truncated tiles (`u...`, `eF...`); "Verified" only when the backend says VERIFIED, otherwise "From your passport" or "Editable"; one "Step X of N" progress with a "Still needed" hint; Passport modal with dialog semantics, lock and cooldown note before saving, "saving does not verify" note, inline blur validation, focus on open, Tab trap, Esc and focus restoration, mobile keyboard scroll-into-view. Production passport placeholder text (`rkrashik`, `SIUU`) lives in game configuration data and needs an admin edit; the code defaults and seed are generic now.
- Experience (#94): hub never shows an undrawn registrant another player's match; first-round labels from the field size; one bracket renderer (double-elimination lanes, Swiss boards, Battle Royale lobbies, round chips, two-letter avatars); detail Overview, Schedule and Rules reworked (no duplicate timeline, stock venue photo, empty "Pending Upload" tiles or alarm-red acceptance box; times carry the timezone); Prizes and Participants rebuilt; hub Squad (registered captain vs in-game leader, readiness next step), Results (provisional vs final, no "1st - 1st") and connection indicator ("Real-time" / "Auto-refresh", not "offline"); neutral palette, no cyan.
- Format coverage on synthetic fixtures: single and double elimination, Swiss, round robin, group + playoff, Battle Royale squads, team tactical, Duo, full-capacity events; identities anonymous, non-participant, solo, undrawn, captain, squad owner, organizer.
- Tests after the release closure, `apps/tournaments/tests` (executed / failed / errors / skipped, passed): master `13eaaf76` 1131 / 70 / 3 / 27 (1031); #95 1179 / 48 / 3 / 27 (1101); #94 1271 / 9 / 3 / 27 (1232). The two `apps/user_profile` activity test files ran alongside: 19 / 0 / 0 on both. No failing test id is new against master or against the previous head of the same branch. #96 ran `apps/organizations/tests`: 1120 / 164 / 2 / 19, the same failing ids as master (1106).
- #94's 12 remaining failures, all failing on master too: dispute contracts (`TestMatchDispute` 2, `TestDisputeService` 2), `test_toc_matches_api` (2, reset endpoint), `TestSwissTOCClassification` (2), `test_player_dashboard` (link), `test_result_evidence_cleanup` (`completed_at` removed), `test_toc_brackets_service` group + playoff seeding, `test_p3_p4_systems` (Windows tzdata). #95 alone also fails fixture-based tests that only #94 repairs (mostly `test_post_finalization` and `test_rewards_read_model`, "rules_applied cannot be blank").
- These totals come from local runs with libmagic import disabled (it crashes on the Windows test machine). CI runs a focused subset, so green CI does not mean a green suite.
- Integrity follow-ups (#95): ambiguous solo identity now fails safely through finalization (`_guard_complete` refuses "Cannot tell which entrant won", placements and third place resolve strictly); a second group stage in one tournament is refused with a clear message (groups and standings are tournament-scoped, which was the cause of "Expected 2 groups, found 6"); team registrations skip the solo-only join activity event (it raised and logged an error; per-player team events would need a schema change because `UserActivity` is unique per source and type).
- Hub tabs (#94): My matches and the phone Match Lobby show one next step per match (opponent pending, awaiting schedule, scheduled, check-in, room open, in progress, report result, score sent, under review, played), disputed matches stay under current matches, Battle Royale shows lobbies with the squad's own placement (no two-sided card), no invented 0-0 or response-time promises; Schedule, Participants, Rulebook and Support tidied; Standings name a champion only once the tournament is completed.
- Open: owner decision on an explicit waitlist enable field; production passport placeholders (Admin > Games > eFootball > player identity configuration: set the `username` placeholder to "Your in-game username" and `team_name` to "Your team name"; `seed_games` would also overwrite them and needs approval); per-player team join events; multi-stage group stages; legacy `GroupConfigView` format string; game-specific scoring and playoff transition rules only partly reviewed; real-device and in-game rehearsal (emulation only so far).
- Local review: `Artifacts/tournament-ux-review/` (`seed_review.py`, `build_links.py`, `verify_links.py`, `verify_matrix.py`, `review_links.html`, `start_preview.ps1`), preview `http://127.0.0.1:8890`, loopback only, synthetic database. 124 links in the index (123 open cleanly; the other is the intended 404 for a draft's `/register/`); the only non-200 is the intended 404 for a draft's `/register/`.

### Release closure (2026-12-12)

- Authorization hotfix OLUX-24 is separate: draft PR #96 (team invitation expiry and recipient), based on `master`, independent of #94/#95. Deploy it on its own; do not fold it into the tournament branches.
- Blockers from the independent review, fixed in #94 with tests: mobile waitlist response; organizer and staff Hub shows the event's open work instead of a player's match (players-and-organizers switch with `?view_as=participant`); a known opponent without a kick-off time is "awaiting schedule", not "scheduled"; Quick Join and Duo waitlist consent; waitlist cap 0 parity.
- Integrity, fixed in #95 and copied to #94, each with a test: team, Battle Royale and removed-entrant numbers were credited to unrelated accounts in the win/loss activity feed; certificates ignored both off switches, hid failures and could leave a record without files; every single round-robin match was "Round 1"; 15 read-model tests never executed.
- Certificate contract: the completion pipeline issues one participation certificate per `confirmed` entrant (not `auto_approved`), when both `enable_certificates` and the prize setting are on. Winner and placement certificates are not issued; do not advertise them. The unused `apps/user_profile/services/certificate_service.py` still imports a model that does not exist.
- Result auto-confirm runs as a server sweep (24 h). No participant screen promises it.
- Data already written is untouched: win/loss activity rows recorded for team or lobby results before this fix remain wrong. Removing or rebuilding them needs owner approval.

#### Waitlist enable field (proposal, not implemented)

Add `waitlist_enabled` (boolean) beside `max_waitlist_size`, where 0 keeps meaning unlimited. Migration: add the column with default `True`, so every existing event behaves as today; organizers then turn it off per event. A later change may set the default for new events. Entry points to update together: `register_participant`, wizard, Quick Join, Duo invite, mobile eligibility, organizer settings. Mobile contract stays additive: a disabled waitlist reads as `full`. Rollback: drop the check, keep the column.

### Final acceptance additions (2026-12-13, #94)

- Game Passport: organizer setting `config['require_game_passport']` (absent = required, so existing events are unchanged; solo events only; locked once registration opens). No migration.
- Quick Join is Bangla by default with an English switch; `QUICK_JOIN_LANG` overrides the default.
- Group ties: the game's rules, then a head-to-head mini-table, then a recorded organizer decision. Open group disputes and unresolved qualifying ties block the playoffs. Group results lock while a playoff bracket exists (reset it first; refused once a playoff match is played).
- Live draw: optional per-device music and spoken reveals (browser voices; text only where no voice exists).
- Verification is targeted tests plus one Passport-free journey on a synthetic database. There is no full-suite result for the final revision: the whole-repository run hangs at `test_completion_certificates.py::test_a_render_failure_is_reported_and_leaves_no_half_made_certificate`, which hangs the same way on `0167487e`.
- Release: no migration; run `collectstatic` (new `static/tournaments/draw/`). Rollback is the previous revision; the only new data are optional JSON keys that older code ignores.
- Open: the mobile app still requires a Passport; draw does not disclose byes beforehand.

### Registration and match polish (2026-12-13, #94)

- eFootball entry asks for the User ID; in-game username, Dream Team name and Messenger name are optional, KONAMI ID is hidden. Organizers set Required/Optional/Hidden per field on TOC > Registration form (locked once registration opens). Help text in Bangla and English; menu names are not device-verified.
- Free solo events with no configured contact channel no longer require a phone number (the account email is the contact).
- Registration routes apply the same eligibility and field rules; drawn group results stay locked on every save path; organizer results are written to the match history; "force complete" needs a recorded result.
- Match lobby restyled (charcoal, cream, gold); TOC light theme contrast fixed and a light/dark button added.
- Release: run `migrate` (data-only `games.0015`, identity field defaults and placeholders for eFootball) by hand; the build does not migrate.
- `games.0015` cannot restore old values when reversed. Keep a copy first, on the production shell:
  1. Before `migrate`: `python manage.py dumpdata games.GamePlayerIdentityConfig --indent 1 -o identity_before_0015.json` (use `-o`; redirecting stdout mixes in startup messages). Copy the file off the server: the server disk does not persist.
  2. Restore: put the file back and run `python manage.py loaddata identity_before_0015.json`. It overwrites every identity field row with the saved values (timestamps to the millisecond); rows added later stay.
  3. To run the migration again afterwards: `migrate games 0014`, then `migrate games`.
- Open: mobile app still requires a Passport; required custom contact channels send Quick Join players to the full form; custom registration questions have no TOC editor; no WhatsApp sign-in exists.

### Deferred until after the eFootball pilot (owner decision, 2026-12-12)

Feature scope is frozen. Pick these up only after the pilot, unless one blocks it. The pilot is free entry: no wallet charges, cash payouts, withdrawals or KYC-dependent prizes.

- KYC prize requirement (`require_kyc_for_prizes`): not enforced yet; do not rely on it.
- Profile match statistics for solo matches that store registration IDs: fix prepared, not merged.
- Historical statistics reconciliation (draft PR #100).
- One-off transition for invitations that predate expiry: prepared, not merged or run.
- Waitlist enable field (proposal above).
- Baseline test-suite stabilization.
- Non-tournament modernization and advanced visual refinements.
- WhatsApp sign-in (investigation only; nothing built).
- Mobile app: support solo events that do not require a Game Passport.
- Custom music selection for the live draw.
- Reward and payout architecture (the pilot has no paid entry, prizes or withdrawals).
- Full test run hangs in `test_completion_certificates.py` (render-failure case); known legacy suite failures are listed under CL-01.
- Other unsupported or incomplete features.
- Operations: provider database backups and branch protection on `master`.
- Dispute ruling ("submitter / opponent wins") closes the dispute only; the organizer then enters the final score under Matches.
- Conflicting score reports do not raise a dispute by themselves: the match waits in "Pending result" until a player disputes or the organizer enters the score.
- Player check-in for team events without a lobby record (solo and Duo use the event check-in settings).
- Check-in window length differs between the event page settings and the check-in service default (30 minutes).
- Tournament creation wizard, deferred after the pilot (accepted, PR #103, live 2026-12-13):
  - Shared rendering between creation previews and the public Tournament Detail page (current preview is representative only).
  - Correct banner and logo aspect ratios and cropping.
  - Premium game-adaptive visual identity (beyond the current per-game accent).
  - More refined sidebar navigation and purposeful motion.
  - Visual tournament-format diagrams.
  - Removal of redundant summaries and progress indicators.
  - Full native-app-quality mobile creation experience.

## OL-DOC-01

**Development management workspace — documentation / DONE (PR #38 merged)**

- Objective/scope: the ten Development documents, narrow tracking exception, active-document policy and entry-point links; application/infrastructure changes excluded.
- Dependencies: owner review and Git delivery; does not block urgent approved OL-01 work.
- Evidence: [PR #38](https://github.com/rkRashik/DeltaCrown/pull/38) merged at 2026-10-29 19:05:48 +06:00 with four documentation commits, final head `418ec5d2`, merge `e1ef7372`. Original `330a9f63` was not the final head. STATUS/CHANGELOG retain documentation checks and baseline failures; that PR made no application implementation or deployment.
- Acceptance: all ten documents tracked, only reviewed paths committed, private collections preserved, local links/anchors validated, public-safe evidence, dedicated branch/PR delivered and owner review recorded.
- Next action: maintain this workspace through future task PRs. OL-01 remains unresolved independently.

## Tournament interface redesign (TUI)

Owner decision 2026-12-19: implement the approved design in the real pages, in one pass, and show it only when built and tested. No version names in code, files or branches; the previous skins are removed, not layered over. Branch `feat/tournament-ui-redesign` (isolated worktree, never the live checkout). Design record: [DESIGN.md](../../DESIGN.md).

| ID | Work package | Status | Done when |
|---|---|---|---|
| TUI-01 | Foundation: dark and light tokens in `competition-tokens.css`, one `hub.css` (replaces `hub-player.css` and the layered skins), persisted theme toggle, shared motion, toast and chrome auto-hide | DONE | One Hub stylesheet, no unused selectors from the removed skins, both themes pass contrast |
| TUI-02 | Hub app shell: phone header with mini hero, five-item dock (Home, Fixtures, Table, Updates, More) and More sheet; desktop sidebar and top bar | DONE | Same routes and hooks as before; 390 and 360 px without sideways scroll or targets under 44 px |
| TUI-03 | Hub Home: match pass for every state, step tracker, ring countdown, rank, updates, road to the trophy, live now | DONE | Every lobby and outcome state renders one primary action; no duplicate status text |
| TUI-04 | Fixtures, Table, Bracket, Updates: segmented filter, day strip, filter and sort sheet, qualification zones, group labels | DONE | Today first while live; one action per row; group label on every group fixture |
| TUI-05 | Remaining Hub tabs on shared components: rules, prizes, players, resources, squad, support, clips | DONE | No legacy skin classes left in templates or scripts |
| TUI-06 | Detail desktop: poster hero, sectioned layout, media rail, per-game wording | REOPENED as TUI-11 | Owner review 2026-12-19: only the hero changed; the panels kept the old design |
| TUI-07 | Detail mobile: card layout, sticky section tabs, auto-hiding header and dock | REOPENED as TUI-11 | Same review |
| TUI-08 | Match Center and Arena: per-game scoreboards (pitch, HUD, lobby), stream and highlights, Arena built on the same card | DONE | Arena results open the Match Center; one card component |
| TUI-09 | Backend additions: per-game wording in the game registry, map name per Valorant game, Hub payload fields, tests | DONE | Targeted tests pass on the local PostgreSQL |
| TUI-10 | Cleanup and verification: dead CSS, JS and template removal, test sweep, screenshots at 360, 390 and 1440, contrast, docs | DONE (owner review pending) | Verify script clean; repository hygiene clean; evidence in STATUS |
| TUI-11 | Detail rebuilt to the approved prototype on desktop and phone: one responsive template with partials, one stylesheet, one script. Tilted poster card, stats ledger, stage road, sticky tabs, overview bento per phase, fixtures with day strip and status sections, tables with qualification zones and form, bracket with connectors, players, rules, prizes podium. Organizer widgets redrawn and shown only when configured; inline editing becomes one Customize dialog on the same save endpoint. Names and avatars from `ParticipantIdentityService` everywhere | DONE (owner review pending) | `_detail_mobile.html`, the widget stack, widget styles and widget methods deleted; no old Detail classes left; tests updated |
| TUI-12 | Platform theme: one saved preference (`ol-theme`), `data-ol-theme` on `<html>` for pages built for it (Detail, Hub, Match Center, Arena), set before paint; nav and footer light layer; toggle in the nav; the Hub's own key folded in. Other pages stay dark until converted | DONE (owner review pending) | No flash on load; both themes pass AA on every converted page; unconverted pages unchanged |
| TUI-13 | Hub fidelity pass against the prototype at 1440, 390 and 360 in both themes | DONE (owner review pending) | Side-by-side screenshots match the prototype layout |
| TUI-14 | Verification and docs for TUI-11 to 13: tests, verify script, documentation and hygiene checks, contrast scans, screenshots, preview logins | DONE | All green; owner review requested once |

| TUI-17 | Platform redesign, page 1: Home rebuilt as one responsive page on the shared competition tokens (dark and light), poster hero with 3D tilt, live ticker, event rail with game chips, steps, game rail, ladder and top squads, modes, roles; old desktop/mobile duplicates and four old home assets removed | DONE (owner review pending) | Siteui tests, hygiene and verify pass; phone and desktop checked in both themes |
| TUI-23 | Top navigation bar and desktop footer polish (spacing, sign-in area, mobile menu, footer link density) | PLANNED (owner request 2026-12-20) | Footer is Tailwind-heavy; do with the nav as one pass |
| TUI-24 | Rank tier identity everywhere: apply the per-tier icon and colour (home ladder pattern) to leaderboards, team hub and ranking-about; replace remaining dated icons across the platform with the filled-tile style | PLANNED (owner request 2026-12-20) | Home page done; other pages follow as they are redesigned |
| TUI-25 | Reschedule flow: expired-match popup with free time slots, opponent notified in-app and by email, organizer fallback (also the only path when player rescheduling is off) | DONE (local, unpushed) | Slots, propose-on-expired and ask-organizer endpoints in `views/hub.py`. Still open: opponent response sheet polish, organizer-side list of pending proposals in TOC |
| TUI-27 | Sign-up as a short guided flow (step cards: account, email code, profile) instead of one long form; sign-in passkey and email-code screens restyled on the same aura card | PLANNED | Compact aura card with live password strength done in TUI-26 |
| TUI-28 | Light theme for the rest of the platform (profile, teams, dashboard, wallet, community) and the optional third colourful theme | PLANNED | Dark/light today covers home, tournaments, Hub, Match Center, Arena |
| TUI-29 | Verification gaps: Safari, Firefox and a real phone; Dota 2 and Swiss views; Arena at 360px; e2e smoke test setup (tests/e2e needs a browser fixture) | PLANNED | Never exercised, not known to fail |
| TUI-30 | Per-map scoreboard entry in the organizer form for Valorant, CS2 and MLBB so the map tabs fill with real data (public tabs shipped in TUI-26; seed data only so far) | PLANNED | Needs organizer-side form and OCR changes |
| TUI-26 | Fifth owner review: home hero carousel with clickable live-match card, per-map scoreboards on Match Center, per-tier icons and colours, phone footer only on discovery pages, compact sign-in/sign-up with aura and password-strength line, compact Hub sidebar header, reschedule quick picks | DONE (owner review pending) | Tests, verify and hygiene pass; browser checked |
| TUI-22 | Notifications: complete redesign of the bell dropdown and the /notifications/ page (responsive, grouped by day, icon-first, clear unread state, native-app sheet on phones, fix the notifications_client.js CSP errors) | PLANNED (owner request 2026-12-20) | Dropdown overflows and the page is not responsive today |
| TUI-18 | Platform redesign, page 2: Tournament list (/tournaments/) | DONE (local, unpushed) | Second pass after owner rejected the first layout: cinematic full-bleed hero (3D poster, countdown, thumbnail progress), left status + per-game-colour filters, 3D tilt poster cards, right rail. One responsive template; old phone feed, filters sheet and list stylesheets removed |
| TUI-31 | List page polish (owner review): small phone hero, footer only on home on phones, game marks that always show (own icon, else a genre glyph), a gaming live icon instead of the equaliser, clean search field, status and game pickers that need no swiping, filters that apply without a page reload | DONE (local, unpushed) | Same page as TUI-18; platform-wide live icon and game marks follow in TUI-24 |
| TUI-32 | Platform redesign: Arena (/arena/) as a scores hub for every tournament, in the spirit of FotMob and Cricbuzz: a 7-day strip (yesterday, today, tomorrow, calendar), what is on air first, matches in tight rows grouped by tournament (time or status, both teams, score, one-tap stream or highlight), status tabs with counts, clips grid, in-page player sheet, swipe to change day, no footer | DONE (local, unpushed) | Replaces the earlier list-style Arena. Per-game row shapes beyond versus and lobby (map strips) can follow with real data. Not yet checked: Safari, Firefox, real phones |
| TUI-34 | Animated icons across the platform: `static/ownlobby/icon-motion.css` gives each sprite icon a meaningful loop and a colour that matches its meaning (live red, prize gold, open green, waiting amber, time blue); loaded on the tournament list and Arena | PARTIAL (list and Arena done, local) | Extend to home, Hub, Detail and the rest as each page is redone; scope selectors to the page root class |
| TUI-39 | TOC Media library (owner request 2026-12-21): card grid instead of a table; type (Short clip, Highlight, Full match) stored on the submission; filters by type, match, review state and search; built-in player (Drive preview) with a side panel to set type, match and player and Save & next; one-tap suggested match from the submitter's own matches | DONE (branch feat/toc-media) | Thumbnails not built (Drive thumbnails need an authenticated fetch). Public clips: the organizer ticks "Show on the match page" in the player; the public match page lists it under Videos and plays it in a native player through an OwnLobby stream URL (no Drive or YouTube branding, no download button, Drive link never exposed; the file stays private in Drive). A determined viewer can still save a stream, so this stops casual downloads only. The stream holds a web worker per viewer: move to a CDN or object storage if match pages get heavy traffic. Arena rows do not show a video marker yet. Migrations 0071 (`kind`) and 0072 (`is_published`) |
| TUI-40 | Hub match cards in the Arena style (owner request 2026-12-21): the Hub Fixtures list should use the Arena "Today" row look (game header strip with tinted gradient, centred home crest, time pill, away crest, round check circle) instead of the current List and Cards views | DONE (2026-12-22, PR pending) | Fixtures rows use the Arena centred layout (state mark, crest, score or time pill with group and best-of under it, crest, media marks); day headers tinted with the game colour; Rows/Cards toggle kept (owner review 2026-12-22: Rows is the new default); Home "Your matches" keeps the compact row. Checked at 1440, 390 and 360 px, no horizontal overflow. Same review: Detail Fixtures filter bar rebuilt as one tonal family (no box inside a box): tabs All / Mine / Live / To play / Played with counts, one Filter button (Group, Quick filter: Starting soon / Needs a score / Close results, Sort) with an active count and Reset; a filter with nothing on the chosen day jumps to the nearest day that has matches |
| TUI-41 | Knockout bracket wrong on Detail and Hub for Group + Playoff (owner report 2026-12-22, live eFootball Cup) | DONE (2026-12-23, merged PR #149) | Cause: coordinate fallbacks matched group fixtures to knockout nodes with no match yet (same round and match number), so group results showed as quarter-finals. The tournament-wide fallback now applies to pure knockout formats only (read model, `resolve_match_for_node`, TOC node serializer, repair command); Detail lays knockout columns out from the bracket tree, so byes and waiting rounds show every slot (Playoff Round 4, Quarter-finals 4, Semi-finals 2, Final). Display-only: no data or migration. Reproduced and verified on the local preview DB (rolled back) |
| TUI-42 | Knockout bracket redesign: Tree and Matches views on Detail and Hub (owner request 2026-12-23) | DONE (2026-12-23, PR pending) | One model built from the bracket tree (`apps/tournaments/services/bracket_view_model.py`) feeds one renderer (`static/tournaments/js/ol-bracket.js`, `static/tournaments/css/ol-bracket.css`) on the Detail Bracket tab and the Hub Bracket API (`view_model`). Tree: byes beside their Playoff feeder, group seeds (A1), winner's path in gold, live and final states, champion and prize. Matches: round sections with where each winner goes next. Search highlights a player; the viewer's matches are marked. Colours come from the competition tokens, so dark and light follow the site theme. Single elimination and Group + Playoff only; double elimination, the pre-bracket projection and TOC keep their renderers. Display-only, no migration. Checked on a local Group + Playoff preview at 1440, 820, 390 and 360 px in both themes; 70 related tests pass. |
| TUI-35 | Arena round 2 and Match Center stage (owner review 2026-12-20): centred match rows (name, crest, score, crest, name) with a list option; Customize sheet (layout, favourite games and teams, only-mine switch; kept in the browser); video plays in place instead of a popup; calendar button opens the date picker; game picker and search on one phone line; Match Center scoreboard rebuilt as a stage in the game's colour (pitch sweep, radar rings, diagonal slash), winner badge, score count-up, no footer | DONE (local, unpushed) | Mirror the Arena choices into /me/settings so they follow the account across devices (not done). Game logos come from `Game.icon`; games without an upload fall back to a genre mark |
| TUI-36 | Real web push for match reminders (needs VAPID keys, a subscription model, a sender and a deploy config change; the Dashboard reminder is the calendar alarm until then) | OPEN - owner approval needed for production config | |
| TUI-33 | Platform redesign: Dashboard (/dashboard/) action-first. One responsive page on the shared tokens: next match or room card with live countdown, a needs-you row (reward to claim, invites, squad join requests, unread alerts), rank, win rate, events and coins, your events as a poster rail, squads, invites and applications with in-place accept, decline and withdraw, the week, daily reward, latest alerts, competitive hub link. Dark and light; no footer | DONE (local, owner review pending) | Removed the duplicate phone UI, `command-center.css` and `.js`, `command_center.py` (cc_data) and the Google Fonts and unpkg Phosphor loads. Dropped boxes: win streak, quick actions, team rank card, wallet card, support and orders. Supersedes TUI-21. Not browser-checked: Safari, Firefox, real phone, accept and decline invite and withdraw (no seed rows) Round 2 (owner ideas): one-tap check-in, calendar export (Google link and .ics with a 15-minute alarm), form guide dots, organizer run desk, pinned squad, overdue-match hint. |
| TUI-19 | Platform redesign, page 3: Public player profile | PLANNED | Same design language, icon-first status |
| TUI-20 | Platform redesign, page 4: Team list (/teams/) DONE locally: one responsive page on the shared tokens with a spotlight reel, game strip that filters without a reload, top-teams podium with tier icons, recruiting squads with role and rank chips, and your teams, organizations and Arena on the side; dropped the old ticker, Match Finder widget, open-challenges list and the separate phone page. Hero rebuilt as a full-width stage with a soft coverflow of the top five and a backdrop that follows the front card (shared partial `organizations/hub/_hero_deck.html`). Related pages DONE locally: the rankings page (/competition/leaderboards/) is a sub page of the team list with the same hero, a game rail of real links (a signed-in player lands on their own game, `?all=1` shows every game), a pinned your-team row, search and tier chips (the old compare and detail modals, season dropdown and infinite scroll are dropped). The slim footer now shows only on browse and information pages and Find a team (/teams/find/) now follows the platform theme, uses the gold brand button and a denser card grid, and has no ticker. Round 2 (owner review 2026-12-21) DONE locally: game rail of icon chips on the team list (name shows on the active or hovered chip, swaps without a reload) instead of the dropdown; Organizations as a list with View all; the rankings page has no hero, only a sticky game rail, search, tier chips, a your-team row with points to the next tier and a share button; Find a team lost the spotlight, ticker, stat ribbon and insights rail and shows team banners on its cards; the phone Bracket tab on tournament Detail is full width with one round per swipe. Ideas still open (need new data): follow a team, rank-change arrows, head-to-head compare, weekly movers. Opinion on the gold button (owner asked): keep gold for the one main action per screen and use the soft tonal button (`th-btn--soft`) for the rest; roll that out as its own pass (TUI-23). Next under TUI-20: team detail page, Team HQ manage pages, organization pages | IN PROGRESS | Same design language |
| TUI-37 | Team detail page (/teams/<slug>/) rebuild. Audit 2026-12-21: `team_detail.html` is 30 lines but its partials are about 5,300 lines (`_body` 2,565, `_head_assets` 1,666 of inline CSS, `_scripts` 1,085) on the old competitive design system. Problems seen: hero name is huge and wraps (AIMBOT / ACTIVATED), the 5v5 roster card is oversized and clips the player name ("SUMON.PR / O"), five stat boxes repeat the same zeros (hero, About, side record, Team stats, Team info), mono-font micro labels, Bounty/Missions rows that are empty, a mixed light-theme state, and one long scroll with tabs that are not the only way in. Plan: (1) one responsive page on the shared tokens with a slim hero (banner, crest, name, tier, game, Follow/Apply/Challenge/Manage as the single gold action for the viewer's role); (2) tabs Overview, Roster, Matches, Stats, Trophies as real sections; (3) roster as a compact list or grid of player rows with role icons and captain mark; (4) hide any empty block; (5) one stats strip with a form guide; (6) visitor, member, captain and staff variants; (7) delete `_head_assets` rules and `_scripts` code the new page no longer uses | DONE locally (2026-12-21): hero, tabs Overview / Roster / Matches / Trophies, role-aware main action (Manage, Accept invite, Withdraw, Apply sheet, Follow), empty blocks hidden; old `_head_assets` and `_scripts` deleted (about 2,750 lines). Not carried over: tryout booking modal, streams, merch, sponsors, media lightbox and the Bounty and Missions rows (say if any is wanted back). Next: Team HQ and organization pages | Same design language |
| TUI-38 | Team HQ (/teams/<slug>/manage/) replan, reviewed 2026-12-21 (Haiku map plus Opus architecture review). Findings: 15 sidebar entries, about 540 KB of partials and a 3,900-line script; roles Owner, Manager, Coach, Player, Substitute, Analyst, Scout with captain as a flag; three permission systems (team_authority enforced, per-member toggles never enforced, inline creator checks that 403 org staff); the organization roster lock does not exist; roster size is checked on no join path and staff count as roster slots although `GameRosterConfig` has the rules; org CEO sees the team creator's personal wallet; dead JS endpoints (join-requests handle, player-info and nudge, direct challenge lookup); two tryout systems; unused duplicate JS (`static/teams/js/team-manage-hq.js`). Target: keep the URL, no new product noun (header shows crest and name, button says Manage or My team, title "Manage · Team"); five areas Home, Roster (Lineup, Requests, Invites, Recruiting), Compete, Profile, Settings; one `viewer` permission dict built from team_authority `can_*`; lineup driven by `roster_slot` and the game's roster rules; phone uses the site bottom bar in a team mode, bottom sheets, shared tokens and no CDN libraries; Store, Sponsors and Treasury hidden with data kept; competitive settings (bounty policy) stay in Settings; every old `#hash` link keeps working. Phases: 0a additive fixes now (dead endpoints, own-wallet only, community and chat reads via can_access_team_hq, roster-room check on all join paths behind a default-off flag, delete dead files); 0b after the live tournament (manager hierarchy, block self-slot changes, decide toggles, lock enforcement); 1 shell and Home behind a flag; 2 Roster; 3 Profile and Settings; 4 Compete after the tournament; 5 switch default, 2-week classic soak, delete old code. Never change `team_authority.py` or captain handling while a tournament is live | IN PROGRESS 2026-12-21: owner decisions taken; Phase 0a safety fixes in PR #137 (roster cap flag off by default); new Team HQ (Home, Roster, Compete, Profile, Settings) is the default since 2026-12-21; `?ui=classic` (remembered by cookie) opens the old console for Discord, treasury, store, sponsors, training, media. Left: Phase 0b manager hierarchy and roster lock after the live tournament, rebuild of tryouts/Discord/community, then delete the classic partials and team-manage-hq.js after a 2-week soak | Same design language |
| TUI-21 | Platform redesign, page 5: Dashboard | SUPERSEDED by TUI-33 | |
| TUI-16 | Fourth owner review: bracket drawn on equal-height slots with real connector lines, match-day timeline and plain wording on Rules, My matches rebuilt (results ribbon, one next-up card, upcoming rows by day, needs-attention group), eFootball Match Center shows the full in-game stat screen (OCR, TOC form and storage carry fouls, offsides, corners, free kicks, passes, crosses, interceptions, tackles, saves), Google Drive videos as match highlights (frame-src now allows drive.google.com), third place shows both semi-finalists, name tooltips on avatars | DONE (owner review pending) | Targeted tests, verify, hygiene pass; Drive highlight needs the file shared as anyone with the link |
| TUI-15 | Third owner review (11 points): roster and status pills on Detail Teams, no focus boxes on tabs and Hub menu, groups in A-B-C order, names wrap instead of cutting, prize board with more places and special awards, game-themed Match Center scoreboard, Arena game tiles and versus rows, My matches card, compact match rules, no footer on phone Detail, Hub icon beside the match-room button, and the match room shows a room number only after the host enters one (`public_lobby_info`; start-live now needs a host-entered number) | DONE (owner review pending) | Tests and checks pass; the lobby-number change is a behaviour change to review before release; dead `match-room.js` removed |

Evidence 2026-12-19 (local synthetic data only): Hub, Detail, Match Center and Arena rebuilt on `competition-tokens.css`; `hub-player.css`, `hub-v2.css`, `_arena_mobile.html` and the layered skins deleted. The Arena data contract now passes `family`, `bo_label`, `map` and `result_state_label` (they were dropped from the async payload before, so those labels never showed). Hub light theme: the legacy bracket, fixture-row, support, rules and match-action styles now use tokens; contrast scan over every Hub tab at 390 and 1440 px in both themes shows no failures. Tests: 14 Hub, Detail and Match Center files plus `apps/siteui` and the image policy test pass; `verify_ownlobby.py --collect-static` reports no new failures. Failures that also occur on `master` (stale template names, a Windows timezone mock, dispute fixtures) are untouched. Not checked: Safari, Firefox, physical phones, Dota 2 and Swiss specifics, Arena at 360 px.

Evidence TUI-11 to 14, 2026-12-19 (local synthetic data only): 439 tests across the Detail, Hub, Match Center, Arena and site UI files run (438 pass, 1 skipped). `verify_ownlobby.py --collect-static`, `check_documentation.py --all`, `scripts/ops/check_repo_hygiene.py` and `git diff --check` are clean. A contrast scan of 116 page views (Detail tabs for eFootball, PUBG, Valorant and Dota 2; every Hub tab as player and organizer; Match Center; Arena; both themes at 1440 and 390 px) found 22 real failures, all fixed; the 7 left are text on dark artwork or scoreboard layers the scan cannot see behind, checked by eye. No page errors. Other suites that fail on `master` too (old homepage tagline, wallet and shop routes, missing `partials/nav.html` and `teams/list.html`, `tests/test_tournaments_bugfixes.py`) are untouched. Not checked: Safari, Firefox, physical phones, a third colour theme (not built).

Order: TUI-01, then 02, 03, 04, 05 (Hub), 06 and 07 (Detail), 08 and 09 (Match Center, Arena), 10 last. Each package ends with a browser check on the local synthetic preview. Owner gates unchanged: merge, deploy, production migrations, public links.

## Incident INC-02 and tournament audit (TA)

INC-02, 2026-12-23: the Upstash Redis free plan reached its 500,000-request limit about 12:52 UTC and every page that touched the cache returned 500 for about 14 hours. Mitigated 2026-12-24 03:18 UTC: merged PR #163 (`045edbae`) plus `REDIS_DISABLED=1` on Render, so cache, websockets and the Celery publisher run in process memory (one Daphne process, no worker). The Upstash URL stays saved. Rollback: remove `REDIS_DISABLED` and redeploy `3fa26926` (only after the Upstash quota resets or the plan changes).

| ID | Finding | Priority | Status | Done when |
|---|---|---|---|---|
| INC-02-F1 | A Redis error (quota, timeout, outage) turns into a 500 on any page that reads the cache | P1 | DONE (2026-12-24, PR pending): `deltacrown.cache_backends.FailOpenRedisCache` logs Redis errors and treats them as a miss (`add` succeeds, `incr` acts as a missing key); presence lookups already caught errors | Cache, presence and channel-layer errors are logged and the page renders without them; a test makes the cache backend raise |
| INC-02-F2 | Unknown source of about 21,000 Redis requests a day with one instance and no worker (suspects: channels_redis receive polling per open socket, per-request cache reads, task messages published with no consumer) | P1 | DONE (2026-12-24, PR pending), from source, not measured: channels_redis 4.3 runs a clean-up script and a 5 s blocking pop per process while any socket is open (about 34,000 commands a day). The channel layer is now in memory unless `USE_REDIS_CHANNELS=1` | Request count per source measured on a local Redis before Redis is turned back on |
| INC-02-F3 | Decide the Redis plan: stay on process memory while there is one instance, or move to a paid or self-limited plan | P2 | OWNER DECISION | Decision recorded in DECISIONS; `REDIS_DISABLED` kept or removed on purpose |
| INC-02-F4 | Celery tasks are published with no worker, so they never run: 24-hour result auto-confirm, Discord result and announcement posts, leaderboard refresh, OCR compare, passport verification. With the in-memory broker they also stay in process memory | P1 | OWNER DECISION | Each task is run inline, moved to the in-process scheduler, or dropped on purpose; nothing is queued that no one consumes |

Tournament audit, 2026-12-24: public pages of the live Group + Playoff event (Detail, standalone Bracket, Leaderboard, Group standings, Match Center, Spectator, Arena) read on production, plus source review of the Detail, Hub, TOC and bracket services for every format. Hub and TOC were not opened live (they need a participant or organizer session).

| ID | Finding | Priority | Status | Done when |
|---|---|---|---|---|
| TA-01 | Standalone bracket page (`/tournaments/<slug>/bracket/`, `TournamentBracketView`) is wrong for Group + Playoff: byes show as matches against TBD, two first-round slots are missing, players show by username, the single-elimination final is labelled "Grand Finals" twice and a stray `0">` shows as text. It is the page linked from Match Center, Spectator, Hub calls to action, notifications, Group standings, Leaderboard and the TOC share link | P1 | DONE (2026-12-24, PR #165): `/bracket/` redirects to the Detail Bracket tab (`#bracket`), or the Detail page when there is no tree; old view and template removed | The page renders the shared bracket model (`bracket_view_model` and `ol-bracket`) or redirects to the Detail Bracket tab; links still work |
| TA-02 | Detail stage road skips the Quarter-finals in Group + Playoff with byes: `_road` halves the last round that has matches (Playoff Round, 4) and jumps to Semi-finals. The hero road line omits the Semi-finals | P1 | DONE (2026-12-24, PR #165): road built from the bracket tree; hero line reads Groups → Playoff Round → Quarter-finals → Semi-finals → Final | Road built from the bracket tree; live event reads Groups, Playoff Round, Quarter-finals, Semi-finals, Final |
| TA-03 | Double elimination lanes and labels assume one 16-player layout: Detail marks a match "losers" only for round 5 to 10 (`detail.py`), and the standalone page uses fixed `DOUBLE_ELIM_LABELS`. Lower-bracket matches are numbered from round 1, so they land in the upper lane with wrong names | P1 | DONE (2026-12-24, PR #165): lanes, columns and labels from the node type (`round_naming.double_elim_node_label` / `double_elim_lane`) on Detail, the read model and Match Center | Lane and label come from the node `bracket_type` and `round_naming.double_elim_round_label`; tested with 8 and 16 players |
| TA-04 | Double elimination coordinate collisions, same class as TUI-41: `resolve_match_for_node` (bracket, round, match) and the read model `nodes_by_coord` ignore `bracket_type`, so an empty lower-bracket node can borrow the upper-bracket match with the same numbers (TOC bracket serializer, Hub fallback path) and stage labels can be wrong | P1 | DONE (2026-12-24, PR #165): a match another node owns is never borrowed; the read model infers a node only when one free node has those numbers | Lookups keyed by bracket type; regression test with an empty lower-bracket node |
| TA-05 | Player names differ by page: standalone Bracket, Group standings, Match Center and Arena show usernames, while Detail and Leaderboard show display names; Arena drops some Google avatars | P2 | DONE (2026-12-24, PR pending): Match Center, Arena cards and the homepage ribbons use `participant_identity` (`for_matches`); Group standings redirects to the Detail Standings tab | Every public surface uses `participant_identity` for name and image |
| TA-06 | Match codes disagree: the bracket calls a match P3 while Match Center calls it "Playoff Round · Match 2"; codes run P3, P4, P1, P2 down the tree | P2 | DONE (2026-12-24, PR pending): Match Center and Arena show the bracket code from `bracket_view_model.match_codes` (P3, QF1..); Hub already did. Order P3, P4, P1, P2 is the tree order and matches the announced pairings | One code (P1..P4, QF1..) shown on bracket, Match Center, Arena and Hub, matching the announced pairings |
| TA-07 | Leaderboard page ranks all Group + Playoff players in one table, so rank does not show who went through; Group standings page shows points as `12.00`, has no W-D-L and no tiebreak note | P2 | DONE (2026-12-24, PR pending): the Leaderboard and Group standings pages send Group + Playoff visitors to the Detail Standings tab, which already shows per-group tables | Group formats show per-group tables with qualification marks and the tiebreak order |
| TA-08 | Fan prediction stays open after full time and asks "Who takes the series?" for a single game | P2 | DONE (2026-12-24, PR pending): voting closes at kick-off or once the match leaves the upcoming states (view and vote endpoint); best of 1 with the default question asks "Who wins this match?" | Voting closes at kickoff; best of 1 says "match" |
| TA-09 | Arena content: admin streams are always flagged live (a finished group draw and third-party recordings) and an old Fan Pulse poll about players outside the live event is shown | P2 | OWNER: no code needed, `ArenaStream` already has `starts_at`, `ends_at` and `is_live`; retire the stale streams and Fan Pulse widget in admin | Admin streams have a live window or flag; stale widgets retired (content clean-up needs the owner) |
| TA-10 | Knockout matches created when a winner advances are always best of 1 with no scheduled time (`update_bracket_after_match`), so each Quarter-final, Semi-final and Final must be scheduled by hand in TOC and players get no reminder until then | P2 | DONE (2026-12-24, PR pending): the next-round match keeps the series length of the match that fed it, and TOC Overview warns "N Matches Need a Time" (both players set, no kick-off) with a link to Schedule | Per-round best-of applied; organizer gets a "schedule the next round" prompt |
| TA-11 | Spectator page counts 40 of 44 matches; the event has 51 | P3 | DONE (2026-12-24, PR pending): waiting bracket slots are counted, 51 on the live format | Count from bracket slots |
| TA-12 | Format matrix never walked end to end: Swiss, round robin, battle royale and double elimination on Detail, Hub, TOC and Arena (see TUI-29); the TUI-42 renderer covers single elimination and Group + Playoff only | P2 | TODO | Each format seeded on the local preview and checked on all four surfaces, findings logged here |
| TA-13 | Hub and TOC not audited on production | P2 | TODO | Owner-led read-only pass of the live event's Hub and TOC |

Checked and correct on 2026-12-24: live bracket model (byes A1 to D1 beside P1 to P4, Quarter-final pairings match the announcement), group tables and head-to-head tiebreaks, fixture day counts (40 group matches), bracket advancement runs synchronously on result confirmation (signal), Hub double-elimination lanes use the node's own match.

## Community launch (CL)

Program plan, requirements and checklists: [COMMUNITY_LAUNCH](COMMUNITY_LAUNCH.md). Branch `feature/community-launch`; one PR per sprint.

| ID | Task | Priority | Status | Next action |
|---|---|---|---|---|
| CL-01 | Foundation and security fixes | P0 | REVIEW | Owner review of the Sprint 1 PR |
| CL-02 | Quick Join for every game, registration methods, response import, Admin Add player | P0 | REVIEW | Owner review of PR #87 (stacked on #86) |
| CL-03 | Competition operations: pools, external rooms, pairing import, results, stats | P0 | REVIEW | Owner review of PR #88 (stacked on #87) |
| CL-07 | Mobile sign-in UX (Android and iOS) | P0 | REVIEW | Owner review; real-device check on Android Chrome, iOS Safari and the Messenger in-app browser |
| [CL-08](#cl-08) | Google profile sync | P1 | REVIEW | Staging Google sign-in with a new account and an existing linked account |
| CL-04 | Duo pair registration | P1 | REVIEW | Owner UAT of the Duo rehearsal; release gated on a device check of Co-op Friend Match |
| CL-05 | Organizer Quick Ops and pilot UI polish | P0 | REVIEW | Owner UAT of Quick Ops on a phone |
| CL-06 | Launch readiness and owner acceptance environment | P0 | REVIEW | Owner runs the UAT rehearsal (ops/uat); then release checklist and owner approvals |

### CL-01

**Foundation and security — P0 / REVIEW**

- Done (each with a regression test): date-driven LIVE to COMPLETED now reaches finalize; TOC announcement edit/delete scoped to the URL's tournament; Google sign-in links by email only to verified accounts; player withdrawal no longer fails on save and promotes the waitlist head under lock; registration is one transaction and a concurrent duplicate submit is handled; team minimum roster follows the game config; stale OTP brand assertion replaced by a stricter one.
- Moved to CL-03: the match-completed leaderboard handler reads match participants as objects and silently does nothing; repair it with the stats verification.
- Owner gates (not code): [release checklist](COMMUNITY_LAUNCH.md#release-checklist).

### CL-04 / CL-05 / CL-06

**Duo, Quick Ops, UAT environment: REVIEW**

- Duo (ADR-013): nullable `Registration.partner` (migration `0068`, additive, partial unique constraint `unique_partner_per_tournament`). A pair is one registration, so capacity, draw, bracket, results and the Play page treat it as one entry; the pair shows as "A & B". Routes in: captain gets a signed 3-day partner link (no seat until the partner accepts), "I need a partner" entries paired by the organizer, either way a player can be in one pair only (service guards in `register_participant` and `existing_registration`, plus the database constraint). History and stats get one row per player. Result surfaces (podium labels, announcements) show the pair name.
- Quick Ops `/toc/<slug>/quick/`: one phone page: next lifecycle step (guarded: it cannot start before the bracket exists or finish before there is a champion; closing registration also sets the deadline, because the TOC's date-based auto-advance otherwise reopens it), approve or reject, approve all, join link, tool tiles, English Messenger posts (never room passwords), champion.
- Email-code accounts are renamed from the email-derived name to the in-game name when the Game Passport is first created (public usernames no longer expose an email prefix).
- UAT (`ops/uat`, `settings_uat`): local-only disposable database `ownlobby_uat_test`, emails written to a folder and read at `/__uat__/inbox/`, every request needs an access key, nine isolated browser profiles, reset in one click. Seeds the organizer, eight players, a Solo cup, a Duo cup and a Draft cup; registers nobody.
- Test repairs (no assertion weakened): dispute tests follow the current model (`reason_code`, `opened_by_user`, a submitted result); the team handler test builds its event and fixture correctly.
- Wide regression (apps/tournaments/tests + tests/integration, 2026-12-09): 1084 passed, 107 failed, 17 errors, and the identical 124 fail on the previous commit (checked in a separate worktree): websocket and realtime, security-hardening, read-model, post-finalization, audit-log, round-robin and similar legacy suites. None touch the approved Solo/Duo journeys; none were introduced here.
- Known, not fixed (legacy, outside the approved journeys): `templates/unfold_crispy/layout/table_inline_formset.html` needs `crispy_forms` (unused admin template); team ELO is not published from organizer-entered results (team tournaments only).

### CL-08

**Google profile sync — P1 / REVIEW**

- At successful Google sign-in, use the Google photo as the fallback for an empty uploaded avatar and fill eligible display name and language fields. Existing linked users receive the fallback on their next Google sign-in. See [ADR-023](DECISIONS.md#adr-023).
- Release approved. Apply `user_profile.0049` after focused checks and a confirmed backup, then deploy the verified merge to Render. The database default preserves profile inserts during the rollout and a code rollback.

### CL-07

- 2026-12-17 follow-up / VERIFYING: dedicated Kickoff Hub installation and standalone entry, mobile header cleanup and independent expiring Google login transactions. Physical Android/iOS/Messenger installation and login remain owner acceptance gates. Release checks pending; no production mutation or deployment performed by this candidate.

**Mobile sign-in UX — P0 / REVIEW**

- 2026-12-15 follow-up: prioritize external browser handoff, preserve the shareable join destination and recover a lost OAuth session by restarting, without authenticating a different session. Local regression tests passed; physical Android Messenger and iOS/Google acceptance remain open.

- Done: code box with `one-time-code`, numeric keyboard, `enterkeyhint`, no `maxlength` (a pasted `123 456` or `Code: 123-456` reaches the script whole and the server also strips to digits); auto-submit when 6 digits are in; resend countdown (30 s, enforced server side as well); "Open Gmail / Outlook / Yahoo Mail" shortcut; Android and iOS specific open-in-browser help (the Chrome intent is Android only); join answers kept on the device until the player has joined; the cursor returns to the code box when the player comes back from the mail app; remembered sessions (ADR-019).
- Not applicable: the WebOTP API reads SMS only, and we send no SMS. iOS and Android keyboards still suggest the code from the email because the subject carries it.
- Investigated separately by Codex, not built here: WhatsApp reverse verification, WhatsApp Cloud API feasibility, other mobile sign-in methods.
- Owner gates: ADR-019 approval before deploy; real-device checks (Android Chrome, iOS Safari, Messenger and Instagram in-app browsers, an email app round trip).

### CL-03

**Competition operations — P0 / REVIEW**

- Done: `Tournament.config['competition']` (pool size 4/8, Friend Match or Custom Tournament final, player match room on/off, screenshot off/optional/required, third place); frozen auditable draw with logged reset; in-game Tournament ID, private password, 168-hour expiry warnings and organizer-entered settings per pool or external final; in-game pair import with an on-device screenshot beside the picker; bracket built only once every pool is paired; per-match result rows (score, penalties, walkover, DQ, evidence) through `TOCMatchesService`; third-place match in the final stage; player Play page (pool, room, opponent, results); with the match room off, players are sent from the lobby routes to Play and their result POSTs are refused.
- Stats: player profile history, win counts and `UserProfileStats` recompute read solo matches by user id and team matches by team id (they used Registration ids, so solo history was empty). Organizer results do not publish `match.completed`, so the leaderboard event handler (D4) stays unused on this path; repair it only if leaderboard stats are scoped in.
- Stats (2026-12-09 follow-up): the match-completed handler was dead (wrong event bus, participants read as relations, counters that double count on a correction). A post-save projector now writes one `UserMatchHistory` row per player per match and recomputes `UserStats` from history, so corrections, resets and re-saves leave the numbers right. The old handler delegates solo matches to it.
- Migration `0067` reviewed: two `CREATE TABLE` plus their foreign keys and indexes, nothing existing is altered or rewritten, `makemigrations --check` is clean, it reverses and re-applies cleanly; the foreign keys take brief locks on `tournaments_tournament` and `accounts_user`, so apply it off-peak. Room passwords are plaintext on purpose (shown to that pool's players).
- Owner gates: production migration `0067` (additive), real-device check of a native Custom Tournament imported end to end.

### CL-02

**Quick Join, registration methods, response import, Add player — P0 / REVIEW**

- Done: Quick Join for every game (Google first, email code fallback, Messenger handoff); Quick Join, form and Google Form as independent switches with their own links and a default Register action; Google Form CSV import with column mapping and a per-row duplicate preview; Admin Add player; Google claims passwordless organizer-created accounts; duplicate Game Passport 500 fixed and six stale passport tests updated.
- Evaluated, not built: magic links (ADR-016); Google Forms API sync (ADR-015).
- Owner gates: GitGuardian false-positive triage, production Google callback, real-device checks.


ML-01 ? Organizer media review and library queues. Candidate verification on isolated PostgreSQL.

ML-01 public media: verify section ordering, complete published coverage and exact-match stream authorization in the isolated candidate.

ML-01 playback follow-up: verify progressive Drive playback on ASGI, the public match player in both themes, and reviewed YouTube links with explicit publication. Review and release approval remain pending.
