# Continuation brief

* 2026-12-16: Separate live-draw/TOC follow-up on feature/live-draw-finish. Organizer launch settings are sanitized and sent in the draw session; audience has no music/voice settings panel, only playback activation/mute. A browser-rendered ceremony is not an encoded video stream, and native audio/recording remain device-dependent. TOC evening schedule preset, direct official score path, missing score validation, duplicate click guard and audit note persistence added. Legacy reset tests aligned with the existing confirmation and evidence-archive contract (no production reset logic weakened). Owner review and real multi-device ceremony remain required. Codex Hub worktree untouched.

* [OL-16](BACKLOG.md#ol-16) has a fresh local rehearsal. The private manual dashboard opens the new run by default and can reopen original evidence from the same file. Owner review on physical devices remains open.

* [OL-16](BACKLOG.md#ol-16) owner rehearsal findings take precedence over the earlier candidate. The private issue register lives at `Artifacts/experience-evidence/rehearsal-register/ISSUES.md` in the feature worktree. Use the separate loopback rehearsal copy to exercise mutations. The draft PR remains open for review.

* [OL-16](BACKLOG.md#ol-16) match follow-up. The comparison page opens with the new fixture and Match Room captures. The existing overview and rewards previews remain linked for review in context.

* 2026-12-15, [OL-16](BACKLOG.md#ol-16). The editorial design reset is available in the same local review page, with the prior candidate alongside the revised screens. [DESIGN.md](../../DESIGN.md) records the visual decisions for subsequent competition work.

* 2026-12-15, [OL-16](BACKLOG.md#ol-16). Review all UI phases together using `Artifacts/experience-evidence/review.html` in the isolated `feature/tournament-experience-v2` worktree. The page links to synthetic personas and cases on the loopback preview and includes desktop, tablet and mobile captures. [Draft PR #107](https://github.com/rkRashik/DeltaCrown/pull/107) remains at the owner acceptance gate. The 2026-12-12 integration order below is historical. PRs #92, #94, #95 and #96 are already in master history.

* 2026-12-15, [CL-07](BACKLOG.md#cl-07). Quick Join browser handoff/retry hotfix is separate from OL-16. 89 focused local tests passed; real Android Messenger and Google account callback remain unverified. Keep OAuth state bound to the initiating session. Integrate the hotfix into OL-16 before its release.

* 2026-12-14, [CL-08](BACKLOG.md#cl-08). Local PostgreSQL QA passed 130 tests across Google OAuth, signup recovery, Quick Join, registration and Player Hub. The owner approved release after verification. The rollback target is Render deploy `dep-dcfekcetlv9c73dalhhg` at `ac564d56`. Keep migration `user_profile.0049` applied if rolling back application code. Its database default supports profile inserts from the previous revision.

Updated 2026-12-12. Read [STATUS](STATUS.md), and [OL-15](BACKLOG.md#ol-15) first. Merge draft PR #95 (integrity) before #94 (experience); neither is deployed.

* Local review: `Artifacts/tournament-ux-review/start_preview.ps1` serves `http://127.0.0.1:8890` (loopback only, synthetic database) and `review_links.html` lists every persona and format link. Rebuild fixtures with `seed_review.py`. Section 12 of the links covers registration entry and Game Passport; sections 13 to 15 cover every My matches state, the phone Match Lobby, Schedule, Participants, Standings, Rulebook, Support and Squad. Owner decisions still open: an explicit waitlist enable field (0 stays "unlimited") and the production passport placeholder text (see OL-15).

* Integration order: (1) #96 security hotfix, on its own. (2) #95. (3) Update #94 from `master` with a merge, not a rebase: #94 carries copies of #95 commits, so resolve any overlap in favour of #94, then confirm `git diff origin/master...HEAD` still contains the #95 fixes and nothing from #96 is reverted. (4) #94. Deploys need owner approval.
* Continue OL-14 in the existing worktree on `feature/tournament-experience`. [Draft PR #92](https://github.com/rkRashik/DeltaCrown/pull/92) includes master `d5992319`. Use the private acceptance guide and captures under `Artifacts/tournament-review/`.
* In the isolated rehearsal, review event switching and lifecycle, open a direct Settings category, test the participant drawer, open the registration closure review, and cancel Freeze with Escape. Open Share at 125% Windows scaling and compare the public event with spectator preview. Confirm game-aware controls and repeat the rich-text round trip before owner approval.
* For the release candidate, create a new synthetic eFootball Solo 1v1 draft. Format its description and rulebook, reopen them in Settings, save, and compare the public page and spectator preview at desktop and phone widths. Use only the local rehearsal before launch approval. Private captures are under the tournament worktree's `Artifacts/tournament-review/rc-evidence/`.
* The last independently verified production revision and rollback target are dated in STATUS. Deploys, production migrations, merges and public links require owner approval.
* Do not touch PR #77 or Draft #47 without instruction.
* Tests: start `docker compose -f ops/docker-compose.test.yml up -d`, then `python -m pytest <paths>`; the CI batch runs with `--ds=deltacrown.settings_media_qa` and `DATABASE_URL_TEST` pointing at a local `ownlobby_test`. Never run `manage.py` with default settings locally: the local `.env` points at a hosted database.
* Before any PR: targeted tests, `python scripts/verify_ownlobby.py --collect-static` for template/URL changes, `python scripts/check_documentation.py --all`, `python scripts/ops/check_repo_hygiene.py`, `git diff --check`.
* The owner rehearses with `ops/uat/UAT-Start.bat` and the [UAT guide](../../ops/uat/UAT_GUIDE.md). The launcher writes private credentials locally. UAT requires `deltacrown.settings_uat` and the disposable `ownlobby_uat_test` database. Merge and deploy require owner sign-off.
* Physical Windows scaling, iOS keyboard and safe-area behavior, Android Back, low-end device performance and actual in-game play remain owner or device checks. Freeze records state and a reason. Coordinate participant communication and any match pause separately.
