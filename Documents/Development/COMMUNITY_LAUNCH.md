# Community launch program

Started 2026-12-08 on branch `feature/community-launch` from master `691f9ebd`. Task state lives in [BACKLOG](BACKLOG.md#community-launch-cl) (CL-xx); decisions in [DECISIONS](DECISIONS.md) (ADR-010 to ADR-014); continuation brief in [HANDOFF](HANDOFF.md). This file is the plan, requirements and checklists. Keep it current at every checkpoint.

## Goal

Run OwnLobby's first real community competitions, starting with eFootball Mobile players in Sirajganj (Bangla-first, coordinated on Messenger). OwnLobby is the system of record: identities, registration, rosters, draws, brackets, verified results, match history and stats. Matches are played in eFootball; Messenger is the chat channel; nothing is scraped or automated against either.

## Owner decisions (2026-12-08)

* Solo first. Duo (2v2) is built next and released after Co-op Friend Match is confirmed on a real device.
* Least-friction sign-in: a 6-digit email code for new and returning players. Google is a secondary button outside in-app browsers. Facebook Login is deferred (new Meta app, privacy/deletion endpoints, unverified-email linking risk); it is the first candidate after the pilot.
* The private demo runs on an isolated local database with a recorded walkthrough; no new provider resources.
* Quick Join collects an optional Messenger/Facebook name, visible to organizers only.

Owner decisions (2026-12-09):

* Quick Join works for every game, not only eFootball. The organizer turns it on per tournament.
* No Bangla text. The page is English, visual first (game art, icons, a step track), so players who don't read much still follow it.
* Registration method per tournament: Quick Join link, the OwnLobby form, or the organizer's Google Form.
* Admins get one easy page to add a player (new or existing) to a team and/or a tournament.
* Still open for the owner: competition name, dates, prize, card restrictions, rules text, public announcement timing.

## Game facts the rules may rely on

* eFootball Custom Tournament (v6.0, Aug 2026): knockout only, at most 8 players, entry restrictions by club, league, country or region. It cannot cap special cards, so a card cap is an honour rule checked by squad screenshot.
* Friend Match has co-op rooms; whether 2v2 is available on mobile must be confirmed on a device before Duo is announced.

## Requirements

**Quick Join (CL-02).** The organizer picks "Quick Join link" under TOC → How players join; that keeps one revocable link per tournament, and the tournament's Register button follows it. Opening the link (including Messenger's link preview) writes nothing. English, visual first, mobile first. Sign in or sign up with an email code; existing accounts are never linked on an unverified email. Fields: the game's own required identity fields (dropdowns for region, server or platform; the tournament's platform is filled in when the game offers it), its in-game name, an optional Messenger name. Team, paid or extra-question tournaments get the quick sign-in, then the full form. The Game Passport is created or updated automatically. Registration reuses `RegistrationService.register_participant` (capacity lock, waitlist, duplicate checks); a repeat submit returns the existing registration. The success screen shows pending, confirmed or waitlisted (with position) and links to the participant hub. In-app browsers get an "open in browser" helper for Google; the email-code path works inside them.

**Registration method (CL-02).** `Tournament.config['registration_method']`: `form` (default), `quick`, or `google_form` (https Google Forms hosts only, never any other redirect). Leaving Quick Join revokes its links. Google Form entries reach OwnLobby through Admin → Add player.

**Admin Add player (CL-02).** `/admin/players/add/`: find or create the account (no password, unverified until the email owner signs in by code; a missing email gets a non-delivering placeholder), add to a team roster, register in a tournament (solo player, or the picked team with its roster snapshot), optionally confirm. One transaction; any failure saves nothing.

**External operations (CL-03).** A per-tournament operations block in `Tournament.config['operations']`: lobby on/off, check-in required, players submit results, organizer-only results, external pairings, evidence required. Defaults reproduce today's managed behaviour, so existing tournaments are unchanged. With the lobby off, players see opponent, round, room code (participants and staff only) and "result recorded by organizer", never lobby steps.

**Pools and brackets (CL-03).** 8, 16 or 32 players form one single-elimination bracket whose 8-slot subtrees are the pools (Pool A = slots 1-8, and so on). One auditable draw per tournament (raw seed, algorithm version, frozen confirmed roster and its hash, who and when); a re-draw needs a logged reset before any match is played. The organizer imports the actual in-game first-round pairs per pool; OwnLobby never invents competing pairings. Pool winners meet in the optional final stage.

**Results and evidence (CL-03).** Organizer quick entry per match (score, penalties winner when level, walkover), bulk entry for a round, private screenshot evidence visible to participants and tournament staff only, safe correction until a dependent match is played, completion that publishes the champion and feeds profile history and stats. Screenshot recognition is optional and never blocks a result.

**Duo (CL-04).** Pair registration on `Registration` (captain plus confirmed partner), not temporary teams. Self-selected partners via an invite link; organizer pairing for players who join alone. History is recorded for both players.

**Organizer Quick Ops (CL-05).** One mobile page inside the TOC permissions: registrations and waitlist, join links, draw, pools and pairing import, room codes and schedule windows, results with evidence, corrections, champion, and copy-ready Messenger messages.

**Design (CL-05).** Use the OwnLobby tokens (`static/ownlobby/brand-tokens.json`), no platform redesign. Review rendered screenshots at 320, 360, 390, 430, 768 and 1280 px. 44 px touch targets, visible focus, AA contrast.

## Sprints

| Sprint | Tasks | State |
|---|---|---|
| 1 Foundation and security | CL-01 | In review |
| 2 Quick Join, registration method, Add player | CL-02 | In progress |
| 3 External competition engine | CL-03 | Planned |
| 3b Duo | CL-04 | Planned, release after device check |
| 4 Quick Ops and premium UI | CL-05 | Planned |
| 5 Launch readiness and demo | CL-06 | Planned |

Each sprint ends with a PR to master for owner review. No merge, deploy, production migration or public link without owner approval.

## Testing checklist

Automated (local `deltacrown_test` / `ownlobby_test` only, never production):

- [x] Date-driven LIVE to COMPLETED reaches finalize
- [x] TOC announcement edit/delete limited to the URL's tournament
- [x] Google links by email only to verified accounts
- [x] Withdrawal saves and promotes the waitlist head in order
- [x] Registration is one transaction; a concurrent duplicate submit is not a server error
- [x] Team minimum roster follows the game config
- [x] Quick Join: new signup, existing login, unverified-account password removal, preview GET writes nothing
- [x] Quick Join: revoked and expired links, duplicate submit, concurrent last seat, waitlist position, private fields
- [x] Quick Join for any game: game-specific fields and dropdowns, platform from the tournament
- [x] Registration method: Quick link redirect (no login wall), Google Form allowlist, links revoked on switch, no loop for team tournaments
- [x] Add player: new/existing account, username conflict, rollback on failure, team roster plus team registration, admin-only page
- [ ] 8/16/32 pools, reproducible frozen draw, pairing import guards
- [ ] Penalties, walkovers, advancement, correction blocking, completion, history and stats
- [ ] Lobby off and managed-mode regression; evidence access for participant, staff, outsider, other tournament
- [ ] Duo partner invite, organizer pairing, roster integrity, both players' history
- [ ] Playwright screenshots at all widths; accessibility pass (Quick Join: done at 320-1280, no overflow; rest pending)
- [ ] Full CI-equivalent batch green on the sprint PR

Owner, on real devices (not claimed by automation):

- [ ] Android Chrome and the Messenger in-app browser: open link, sign up by code, join
- [ ] Native Custom Tournament pairing imported into OwnLobby and matched
- [ ] Co-op Friend Match 2v2 availability (gates Duo)
- [ ] Production email delivery and Google callback

## Release checklist

- [ ] Owner decision on PR #77 (wallet PIN)
- [ ] OL-02 signing-key rotation decision ([runbook](../../docs/runbooks/signing-key-rotation.md))
- [ ] OL-01 provider-side confirmation
- [ ] Supabase backup confirmed and a restore drill into a scratch database
- [ ] Production migrations listed (all additive) and approved
- [ ] Rollback target recorded; code rollback is safe because migrations only add
- [ ] Event-day capacity: memory headroom on the 512 MB instance, lifecycle cron behaviour
- [ ] Private demo completed and walkthrough reviewed by the owner
- [ ] Owner approves release, then deploy, then public link
