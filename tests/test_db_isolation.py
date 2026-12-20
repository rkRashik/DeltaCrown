"""OL-ISO-01: fail-closed database/integration isolation. No database or network needed."""
import re
import unittest
from pathlib import Path

import importlib.util

ROOT = Path(__file__).resolve().parents[1]
# Load by path: importing the deltacrown package would require Django settings.
_spec = importlib.util.spec_from_file_location("db_guard", ROOT / "deltacrown/db_guard.py")
g = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(g)
HOSTED = "aws-0-ap-south-1.pooler.supabase.com"


def check(host, env=None, argv=("manage.py", "runserver"), modules=()):
    g.check_connection(host, env=env or {}, argv=list(argv), modules=set(modules))


class ConnectionGuard(unittest.TestCase):
    def test_local_hosts_allowed(self):
        for host in ("localhost", "127.0.0.1", "::1", "", None, "db", "/var/run/postgresql"):
            check(host)

    def test_hosted_refused_on_a_laptop(self):
        with self.assertRaises(g.HostedDatabaseRefused):
            check(HOSTED)

    def test_hosted_allowed_only_on_render_runtime(self):
        check(HOSTED, env={"RENDER": "true"})

    def test_render_build_with_ci_flag_is_production_not_a_test(self):
        for argv in (("manage.py", "collectstatic"), ("manage.py", "migrate"), ("daphne",)):
            self.assertFalse(g.is_test_context({"RENDER": "true", "CI": "true"}, list(argv), set()))
        check(HOSTED, env={"RENDER": "true", "CI": "true"}, argv=["manage.py", "collectstatic"])

    def test_ci_and_tests_stay_isolated(self):
        self.assertTrue(g.is_test_context({"CI": "true"}, ["x"], set()))
        self.assertTrue(g.is_test_context({"GITHUB_ACTIONS": "true", "RENDER": "true"}, ["x"], set()))
        self.assertTrue(g.is_test_context({"RENDER": "true", "CI": "true"}, ["manage.py", "test"], set()))
        self.assertTrue(g.is_test_context({"RENDER": "true", "CI": "true", "PYTEST_CURRENT_TEST": "t"}, ["x"], set()))
        self.assertTrue(g.is_test_context({"RENDER": "true", "CI": "true"}, ["x"], {"pytest"}))
        self.assertTrue(g.is_test_context({"RENDER": "1", "DJANGO_SETTINGS_MODULE": "deltacrown.settings_test"}, ["x"], set()))

    def test_render_flag_does_not_unlock_tests_or_ci(self):
        for env, argv, mods in (
            ({"RENDER": "true", "GITHUB_ACTIONS": "true"}, ("manage.py", "migrate"), ()),
            ({"RENDER": "true"}, ("manage.py", "test"), ()),
            ({"RENDER": "true"}, ("x",), ("pytest",)),
            ({"RENDER": "true", "DJANGO_SETTINGS_MODULE": "deltacrown.settings_media_qa"}, ("x",), ()),
        ):
            with self.assertRaises(g.HostedDatabaseRefused):
                check(HOSTED, env=env, argv=argv, modules=mods)

    def test_there_is_no_hosted_override(self):
        with self.assertRaises(g.HostedDatabaseRefused):
            check(HOSTED, env={"OWNLOBBY_ALLOW_HOSTED_DB": HOSTED})
        for f in ("deltacrown/db_guard.py", "deltacrown/db_backend/base.py", "deltacrown/settings.py"):
            self.assertNotIn("ALLOW_HOSTED_DB", (ROOT / f).read_text(encoding="utf-8"), f)

    def test_scrub_removes_provider_credentials_only(self):
        env = {"CLOUDINARY_URL": "x", "SUPABASE_URL": "x", "MEDIA_PRIVATE_BUCKET": "x", "EMAIL_HOST_PASSWORD": "x",
               "DISCORD_BOT_TOKEN": "x", "DeltaCrownEmailAppPassword": "x", "EPIC_CLIENT_SECRET": "x", "DB_PASSWORD": "x", "OWNLOBBY_MEDIA_MODE": "private", "DB_CONN_MAX_AGE_DEFAULT": "keep", "DATABASE_URL_TEST": "keep", "PATH": "keep"}
        removed = g.scrub_integration_env(env)
        self.assertEqual(set(env), {"DATABASE_URL_TEST", "PATH", "DB_CONN_MAX_AGE_DEFAULT"})
        self.assertEqual(len(removed), 9)


class BackendWiring(unittest.TestCase):
    def test_scrub_runs_after_dotenv_in_runtime_settings(self):
        src = (ROOT / "deltacrown/settings.py").read_text(encoding="utf-8")
        self.assertLess(src.index("load_dotenv(dotenv_path"), src.index("scrub_integration_env()"))
        self.assertIn('not os.getenv("RENDER")', src)  # local development is isolated too

    def test_guarded_backend_checks_before_connecting(self):
        src = (ROOT / "deltacrown/db_backend/base.py").read_text(encoding="utf-8")
        self.assertLess(src.index("check_connection("), src.index("super().get_new_connection"))

    def test_runtime_and_test_settings_use_guarded_backend(self):
        for name in ("settings.py", "settings_test.py"):
            self.assertIn("deltacrown.db_backend", (ROOT / "deltacrown" / name).read_text(encoding="utf-8"), name)

    def test_test_settings_scrub_before_importing_runtime_settings(self):
        src = (ROOT / "deltacrown/settings_test.py").read_text(encoding="utf-8")
        self.assertLess(src.index("scrub_integration_env()"), src.index("from .settings import *"))


class RepositoryHygiene(unittest.TestCase):
    HOSTED_RE = re.compile(r"(supabase\.(co|com)|neon\.tech|rds\.amazonaws|render\.com/|onrender\.com)", re.I)

    def test_ci_workflows_use_synthetic_local_database_only(self):
        for wf in (ROOT / ".github/workflows").glob("*.yml"):
            text = wf.read_text(encoding="utf-8")
            self.assertNotRegex(text, r"secrets\.[A-Z_]*(DATABASE|DB_|SUPABASE|RENDER)", wf.name)
            for url in re.findall(r"DATABASE_URL\w*:\s*(\S+)", text):
                self.assertRegex(url, r"@(127\.0\.0\.1|localhost)[:/]", f"{wf.name}: {url}")

    def test_tracked_compose_files_do_not_target_hosted_databases(self):
        for f in ROOT.glob("*compose*.yml"):
            self.assertIsNone(self.HOSTED_RE.search(f.read_text(encoding="utf-8")), f.name)
        for f in (ROOT / "ops").glob("*.yml"):
            self.assertIsNone(self.HOSTED_RE.search(f.read_text(encoding="utf-8")), f.name)


if __name__ == "__main__":
    unittest.main()
