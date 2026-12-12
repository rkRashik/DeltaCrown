# Continuation brief

Updated 2026-12-12. Read [STATUS](STATUS.md), [OL-15](BACKLOG.md#ol-15) and [TOURNAMENT_INTEGRITY](TOURNAMENT_INTEGRITY.md) first. Merge draft PR #95 (integrity) before #94 (experience); neither is deployed.

* Local review: `Artifacts/tournament-ux-review/start_preview.ps1` serves `http://127.0.0.1:8890` (loopback only, synthetic database) and `review_links.html` lists every persona and format link. Rebuild fixtures with `seed_review.py`.

* Continue OL-14 in the existing worktree on `feature/tournament-experience`. [Draft PR #92](https://github.com/rkRashik/DeltaCrown/pull/92) includes master `d5992319`. Use the private acceptance guide and captures under `Artifacts/tournament-review/`.
* In the isolated rehearsal, review event switching and lifecycle, open a direct Settings category, test the participant drawer, open the registration closure review, and cancel Freeze with Escape. Open Share at 125% Windows scaling and compare the public event with spectator preview. Confirm game-aware controls and repeat the rich-text round trip before owner approval.
* For the release candidate, create a new synthetic eFootball Solo 1v1 draft. Format its description and rulebook, reopen them in Settings, save, and compare the public page and spectator preview at desktop and phone widths. Use only the local rehearsal before launch approval. Private captures are under the tournament worktree's `Artifacts/tournament-review/rc-evidence/`.
* The last independently verified production revision and rollback target are dated in STATUS. Deploys, production migrations, merges and public links require owner approval.
* Do not touch PR #77 or Draft #47 without instruction.
* Tests: start `docker compose -f ops/docker-compose.test.yml up -d`, then `python -m pytest <paths>`; the CI batch runs with `--ds=deltacrown.settings_media_qa` and `DATABASE_URL_TEST` pointing at a local `ownlobby_test`. Never run `manage.py` with default settings locally: the local `.env` points at a hosted database.
* Before any PR: targeted tests, `python scripts/verify_ownlobby.py --collect-static` for template/URL changes, `python scripts/check_documentation.py --all`, `python scripts/ops/check_repo_hygiene.py`, `git diff --check`.
* The owner rehearses with `ops/uat/UAT-Start.bat` and the [UAT guide](../../ops/uat/UAT_GUIDE.md). The launcher writes private credentials locally. UAT requires `deltacrown.settings_uat` and the disposable `ownlobby_uat_test` database. Merge and deploy require owner sign-off.
* Physical Windows scaling, iOS keyboard and safe-area behavior, Android Back, low-end device performance and actual in-game play remain owner or device checks. Freeze records state and a reason. Coordinate participant communication and any match pause separately.
