# Community launch program

Started 2026-12-08 on branch `feature/community-launch` from master `691f9ebd`. Task state lives in [BACKLOG](BACKLOG.md#community-launch-cl) (CL-xx); decisions in [DECISIONS](DECISIONS.md) (ADR-010 to ADR-017); continuation brief in [HANDOFF](HANDOFF.md). This file is the plan, requirements and checklists. Keep it current at every checkpoint.

## Goal

Run OwnLobby's first real community competitions, starting with eFootball Mobile players in Sirajganj (coordinated on Messenger). OwnLobby is the system of record: identities, registration, rosters, draws, brackets, verified results, match history and stats. Matches are played in eFootball; Messenger is the chat channel; nothing is scraped or automated against either.

## Owner decisions (2026-12-08)

* Solo first. Duo (2v2) is built next and released after Co-op Friend Match is confirmed on a real device.
* Least-friction sign-in, no passwords for Quick Join. Facebook Login is deferred (new Meta app, privacy/deletion endpoints, unverified-email linking risk).
* The private demo runs on an isolated local database with a recorded walkthrough; no new provider resources.
* Quick Join collects an optional Messenger/Facebook name, visible to organizers only.

Owner decisions (2026-12-09):

* Quick Join works for every game, not only eFootball.
* English only, no Bangla localization. Non-technical players are served by visual hierarchy, recognizable icons, short labels, progress indicators and minimal text, in the OwnLobby identity.
* Admins get one easy page to add a player (new or existing) to a team and/or a tournament.
* Still open for the owner: competition name, dates, prize, card restrictions, rules text, public announcement timing.

Owner direction update (2026-12-09, after the Sprint 2 report and in-game inspection):

* Registration methods are independent switches, not one choice: Quick Join, the OwnLobby form and an external Google Form can be on together, each with its own link; the organizer picks the default public Register action. Admin Add player stays separate.
* Continue with Google is the primary Quick Join option; the email code is the fallback. Magic links are evaluated, not required. Facebook Login, Discord Login and passkeys are later improvements that must not delay the pilot. No paid SMS.
* Competitions run in three ways: OwnLobby-managed Friend Match, externally managed native Custom Tournament, or a hybrid across stages (for example 16 players in two 8-player Custom Tournaments whose winners play an OwnLobby Friend Match final; 32 players in four pools whose winners play a 4-player Custom Tournament final). The final-stage policy is configurable.

## Game facts the rules may rely on

Confirmed from the owner's mobile screenshots (2026-12-09):

* Native **Custom Tournament**: exactly 4 or 8 participants, knockout only. Owner match participation can be on or off; a non-playing owner is not a participant and can spectate, start rounds and disqualify. Players join by Tournament ID with an optional numeric password (at most 8 digits). Optional third-place playoff. The schedule expires 168 hours after creation; results may be delayed or unavailable after maintenance or expiry. Streaming audio mode, participation restrictions, and history of the 10 most recently joined tournaments.
* **Friend Match**: room numbers, match type, duration, injuries, extra time, penalties, substitutions and intervals, home/away player condition. These are not assumed to exist in Custom Tournament.
* A card cap cannot be enforced in game; it is an honour rule checked by squad screenshot.
* Native 2v2 Custom Tournament is not assumed; Co-op Friend Match availability must be checked on a device before Duo is announced.

OwnLobby stores these as organizer-entered metadata and setup instructions; it never synchronizes with the game.

## Requirements

**Registration methods (CL-02).** `Tournament.config['registration_method']` holds `quick`, `form`, `google_form` (each on/off), `google_form_url` and `default`. Every enabled method has its own shareable link (Quick Join `/j/<token>/`, form `/register/?via=form`, the Google Form URL); the tournament page's Register button opens `default`. Turning Quick Join off revokes its links. Google Form links are limited to Google Forms hosts. All native paths (Quick Join, form, Admin Add player, CSV import) register through `RegistrationService.register_participant`, so the `(tournament, user)` uniqueness, capacity lock, waitlist and duplicate checks apply whichever path a player used; separate Solo and Duo tournaments are separate entries.

**Google Form responses (CL-02).** A Google Form answer is not an OwnLobby registration. The organizer uploads the form's CSV export under TOC → How players join → Import responses, maps columns (guessed from headers), and sees every row's outcome before anything is written: new account, existing account, already registered, invalid email, duplicate email or game ID in the file, game ID owned by another account, invalid game ID. Only ticked importable rows are enrolled on confirm, one transaction per row, with the game's identity validation and Game Passport creation; re-importing adds nobody twice. New accounts are named after the player's in-game name, never the email, and stay passwordless and unverified until claimed.

**Quick Join and sign-in (CL-02).** English, visual first, mobile first; a three-step track (Sign in, Game ID, Joined). Continue with Google leads in normal browsers; Messenger and other in-app browsers lead with the email code and show an open-in-browser helper (Google blocks embedded webviews). The tournament survives the Google round trip (`next`). Signed-in players skip sign-in; Django's two-week session keeps trusted devices signed in. Existing accounts are never linked on an unverified email; an organizer-created passwordless account is claimed by whoever proves the email (code or Google). Fields: the game's own required identity fields (dropdowns for region, server, platform; the tournament's platform is filled in), its in-game name, an optional Messenger name. Team, paid or extra-question tournaments get the quick sign-in, then the full form. GET is read-only; a repeat submit returns the existing registration.

**Mobile sign-in (CL-07).** The code box is built for phones: `autocomplete="one-time-code"` so Android and iOS offer the code from the email, a numeric keyboard, a "Go" key, and no length limit in the markup so a pasted `123 456`, `123-456` or `Code: 123456` is cleaned to digits by script and again by the server; six digits submit automatically. After sending: an Open Gmail/Outlook/Yahoo shortcut for those providers, a 30 s "New code in 28s" countdown, and the cursor returns to the box when the player comes back from the mail app. In Messenger, Facebook and Instagram browsers the Google button is replaced by platform-specific help: Android gets the ⋮ route plus a Chrome button, iOS gets the ••• route to Safari (no Android intent), both get Copy. A browser that drops the tab mid-flow resumes at the code step (the pending email lives in the session) and the game ID, in-game name and Messenger name are kept on that device until the player has joined. Code and Quick-Join-Google sign-ins are remembered (ADR-019). The WebOTP API is SMS-only and not used.

**Admin Add player (CL-02).** `/admin/players/add/`: find or create the account (no password, unverified until the email owner signs in), add to a team roster, register in a tournament (solo player, or the picked team with its roster snapshot), optionally confirm. One transaction; any failure saves nothing.

**Competition operations (CL-03).** `Tournament.config['competition']`: pool size (4 or 8; pools are native Custom Tournaments), how the final stage is played (OwnLobby Friend Match or Custom Tournament), whether players may submit results, whether the OwnLobby match lobby is used, evidence off/optional/required. The bracket is one single-elimination tree; pool rounds and final rounds are blocks of that tree (ADR-011, ADR-017). Tournaments without this block keep today's managed Friend Match behaviour.

**Draw and pools (CL-03).** One active, frozen, auditable draw per tournament: raw seed, algorithm version, confirmed roster snapshot and its hash, balanced assignment into 4- or 8-player pools, who and when. A re-draw needs a logged reset, allowed only before the bracket exists. For each external block (a pool, or an external final stage) the organizer stores the in-game Tournament ID, the optional password (participants of that block and staff only), the creation time (expiry at 168 hours, warnings before it) and organizer-entered settings. The organizer imports the actual in-game pairs, with the in-game screenshot shown beside the picker on the device; OwnLobby never shows a pairing as real before that.

**Results (CL-03).** Player stats read the match rows directly (solo by user id, team by team id), so a correction updates history and win counts with no separate sync. Organizer quick entry per match and per round (score, penalties winner and shoot-out score when level, walkover, disqualification) through the existing TOC match service, so advancement, correction blocking and the completion pipeline are unchanged. Player submission is used only where the organizer allows it. Corrections stay safe until a dependent match is played. Completed matches feed profile history and stats.

**Duo (CL-04).** Pair registration on `Registration.partner` (the captain's registration plus the partner), not temporary teams. The captain gets a signed partner link (3 days, no seat taken until the partner accepts) or asks to be paired by the organizer. One pair is one entry everywhere (capacity, draw, bracket, results, Play page); history and stats are written for both players; podium and announcements show "A & B". Released only after the device check.

**Organizer Quick Ops (CL-05).** `/toc/<slug>/quick/`, one mobile page inside the TOC permissions: the guarded next step, approve and reject, join link, links to the draw/pairs/results page, copy-ready English Messenger posts and the champion. Draw, rooms, pair import and result entry stay on the Competition page.

**Owner acceptance environment (CL-06).** `ops/uat`: a private rehearsal on the laptop and phones (same Wi-Fi) with synthetic players, emails shown at `/__uat__/inbox/`, an access key, isolated browser profiles, one-click reset. It never runs against production and does not test real Google or real email.

**Design (CL-02 onward).** OwnLobby tokens, no platform redesign. Premium, fast, mobile first; no text-heavy screens or generic cards. Rendered screenshots reviewed at 320, 360, 390, 430, 768 and 1280 px. 44 px touch targets, visible focus, AA contrast.

## Sprints

| Sprint | Tasks | State |
|---|---|---|
| 1 Foundation and security | CL-01 | In review (PR #86) |
| 2 Quick Join, registration methods, Add player, response import | CL-02 | In review (PR #87) |
| 3 Competition operations: pools, external rooms, pairings, results | CL-03 | In review |
| 3b Duo | CL-04 | Built, in review; release after device check |
| 4 Quick Ops and premium UI | CL-05 | Built, in review |
| 5 Launch readiness and UAT | CL-06 | UAT environment built; owner rehearsal is the gate |
| 5 Launch readiness and demo | CL-06 | Planned |

Each sprint ends with a PR for owner review. No merge, deploy, production migration or public link without owner approval.

## Testing checklist

Automated (local `deltacrown_test` / `ownlobby_test` only, never production):

- [x] Date-driven LIVE to COMPLETED reaches finalize
- [x] TOC announcement edit/delete limited to the URL's tournament
- [x] Google links by email only to verified accounts; a passwordless organizer-created account is claimed by Google
- [x] Withdrawal saves and promotes the waitlist head in order
- [x] Registration is one transaction; a concurrent duplicate submit is not a server error
- [x] Team minimum roster follows the game config
- [x] Quick Join: new signup, existing login, unverified-account password removal, preview GET writes nothing
- [x] Quick Join: revoked and expired links, duplicate submit, concurrent last seat, waitlist position, private fields
- [x] Quick Join for any game: game-specific fields and dropdowns, platform from the tournament; Google first, Messenger handoff
- [x] Registration methods: combinations, default action, per-method links, form link falls back when off, Google Form allowlist, links revoked when Quick Join goes off, no loop for team tournaments, organizer-only page
- [x] Response import: column guess, every preview status, nothing written before confirm, selected rows only, re-import adds nobody, organizer-only page, bad files refused
- [x] Add player: new/existing account, username conflict, rollback on failure, team roster plus team registration, admin-only page
- [x] Duplicate Game Passport returns 409 (was 500); passport API tests follow the current contract
- [x] 4/8-player pools, 16 and 32 players, reproducible frozen draw, reset rules, pairing import guards
- [x] Penalties, walkovers, disqualification, third place, advancement across stages, correction blocking, completion, player stats
- [x] Rooms: password visibility (participant of that block, staff, outsider), expiry warnings
- [x] Match room off: players sent to Play, result POSTs refused, staff keep access; managed-mode regression
- [x] Organizer page: players refused, cross-tournament match ids refused; Play page for pool members only
- [x] Sign-in: pasted code formats, autofill hints, resend countdown and server wait, mail shortcut by provider, remembered sessions (code and Quick-Join Google only; password logins unchanged), sliding expiry, per-platform handoff, join draft
- [x] Player stats and history: finished solo matches counted once, corrections and re-saves idempotent, handler agrees with the projector
- [x] Duo partner invite, organizer pairing, roster integrity, both players' history (automated; browser rehearsal in Chromium)
- [x] Playwright screenshots, Quick Join and organizer registration pages at 320-1280 (Chromium emulation; no overflow)
- [x] Playwright screenshots, competition page and Play page at 320, 390 and 1280 (Chromium emulation; no overflow)
- [ ] Full CI-equivalent batch green on the sprint PR

Owner, on real devices (not claimed by automation):

- [ ] Android Chrome, iOS Safari and the Messenger and Instagram in-app browsers: open link, Google or code, paste or autofill the code, come back from the mail app, join
- [ ] Native Custom Tournament created, pairing imported into OwnLobby and matched
- [ ] Co-op Friend Match 2v2 availability (gates Duo)
- [ ] Production email delivery and Google callback

## Release checklist

- [ ] Owner decision on PR #77 (wallet PIN)
- [ ] OL-02 signing-key rotation decision ([runbook](../../docs/runbooks/signing-key-rotation.md))
- [ ] OL-01 provider-side confirmation
- [ ] Supabase backup confirmed and a restore drill into a scratch database
- [ ] GitGuardian incidents 42888290 and 42869816: independently checked on 2026-12-09, every credential-shaped value the stack adds is a throwaway test fixture (`Pw!12345`, `AttackerPw!1`, `SetBySomeoneElse1` in two historical commits, gone from the tip; four-to-eight digit room codes), no keys, tokens, credential URLs or high-entropy strings; the owner still marks them as false positives in the GitGuardian dashboard
- [ ] Production migrations listed (all additive) and approved
- [ ] Production Google callback checked; `QUICK_JOIN_GOOGLE=0` hides Google if it fails
- [ ] Rollback target recorded; code rollback is safe because migrations only add
- [ ] Event-day capacity: memory headroom on the 512 MB instance, lifecycle cron behaviour
- [ ] Private demo completed and walkthrough reviewed by the owner
- [ ] Owner approves release, then deploy, then public link
