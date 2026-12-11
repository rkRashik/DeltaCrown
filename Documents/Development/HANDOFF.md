# Continuation brief

Updated 2026-12-11. Read [STATUS](STATUS.md) and [OL-14](BACKLOG.md#ol-14) first.

* Continue OL-14 in the existing worktree. Complete the shared organizer shell, participant workflows, game-specific controls and wider platform inventory. Use the private refinement checkpoint and verify the pilot journey on the final revision.
* [Draft PR #92](https://github.com/rkRashik/DeltaCrown/pull/92) reviews OL-14 on `feature/tournament-experience`, based on master `264b76d9` with Community Launch and mobile discovery PRs #86–#91 merged. Use the UAT organizer account to review the operational tabs, Quick Operations, payment configuration and the private verification note. Then create a draft, open Public preview, and publish the synthetic event with Change stage.
* For the release candidate, create a new synthetic eFootball Solo 1v1 draft. Format its description and rulebook, reopen them in Settings, save, and compare the public page and spectator preview at desktop and phone widths. Use only the local rehearsal before launch approval. Private captures are under the tournament worktree's `Artifacts/tournament-review/rc-evidence/`.
* The last independently verified production revision and rollback target are dated in STATUS. Deploys, production migrations, merges and public links require owner approval.
* Do not touch PR #77 or Draft #47 without instruction.
* Tests: start `docker compose -f ops/docker-compose.test.yml up -d`, then `python -m pytest <paths>`; the CI batch runs with `--ds=deltacrown.settings_media_qa` and `DATABASE_URL_TEST` pointing at a local `ownlobby_test`. Never run `manage.py` with default settings locally: the local `.env` points at a hosted database.
* Before any PR: targeted tests, `python scripts/verify_ownlobby.py --collect-static` for template/URL changes, `python scripts/check_documentation.py --all`, `python scripts/ops/check_repo_hygiene.py`, `git diff --check`.
* The owner rehearses with `ops/uat/UAT-Start.bat` and the [UAT guide](../../ops/uat/UAT_GUIDE.md). The launcher writes private credentials locally. UAT requires `deltacrown.settings_uat` and the disposable `ownlobby_uat_test` database. Merge and deploy require owner sign-off.
* Physical iOS keyboard and safe-area behavior, Android Back, low-end device performance and actual in-game play still need device checks.
