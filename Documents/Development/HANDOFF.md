# Continuation brief

Updated 2026-12-09 (after the owner's direction update). Read [STATUS](STATUS.md) and [COMMUNITY_LAUNCH](COMMUNITY_LAUNCH.md) first.

* Active program: community launch. Branches are stacked, one PR per sprint: `feature/community-launch-sprint1` (PR #86, CL-01), `feature/community-launch-sprint2` (PR #87, CL-02, pushed from local `feature/community-launch`), `feature/community-launch-sprint3` (PR #88, CL-03, in review). Task state: [BACKLOG](BACKLOG.md#community-launch-cl).
* Production is live on master (rollback target in STATUS). Deploys, production migrations, merges and public links are owner-approved only.
* Do not touch PR #77 or Draft #47 without instruction.
* Tests: start `docker compose -f ops/docker-compose.test.yml up -d`, then `python -m pytest <paths>`; the CI batch runs with `--ds=deltacrown.settings_media_qa` and `DATABASE_URL_TEST` pointing at a local `ownlobby_test`. Never run `manage.py` with default settings locally: the local `.env` points at a hosted database.
* Before any PR: targeted tests, `python scripts/verify_ownlobby.py --collect-static` for template/URL changes, `python scripts/check_documentation.py --all`, `python scripts/ops/check_repo_hygiene.py`, `git diff --check`.
