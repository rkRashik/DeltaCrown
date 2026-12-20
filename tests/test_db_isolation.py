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

    def test_render_flag_does_not_unlock_tests_or_ci(self):
        for env, argv, mods in (
            ({"RENDER": "true", "CI": "true"}, ("manage.py", "migrate"), ()),
            ({"RENDER": "true"}, ("manage.py", "test"), ()),
            ({"RENDER": "true"}, ("x",), ("pytest",)),
            ({"RENDER": "true", "DJANGO_SETTINGS_MODULE": "deltacrown.settings_media_qa"}, ("x",), ()),
        ):
            with self.assertRaises(g.HostedDatabaseRefused):
                check(HOSTED, env=env, argv=argv, modules=mods)

    def test_override_must_name_the_exact_host(self):
        check(HOSTED, env={"OWNLOBBY_ALLOW_HOSTED_DB": HOSTED})
        for value in ("1", "true", "other.example.com"):
            with self.assertRaises(g.HostedDatabaseRefused):
                check(HOSTED, env={"OWNLOBBY_ALLOW_HOSTED_DB": value})

    def test_override_never_works_in_tests(self):
        with self.assertRaises(g.HostedDatabaseRefused):
            check(HOSTED, env={"OWNLOBBY_ALLOW_HOSTED_DB": HOSTED, "CI": "1"})
        with self.assertRaises(g.HostedDatabaseRefused):
            check(HOSTED, env={"OWNLOBBY_ALLOW_HOSTED_DB": HOSTED}, argv=["manage.py", "test"])

    def test_scrub_removes_provider_credentials_only(self):
        env = {"CLOUDINARY_URL": "x", "SUPABASE_URL": "x", "MEDIA_PRIVATE_BUCKET": "x", "EMAIL_HOST_PASSWORD": "x",
               "DISCORD_BOT_TOKEN": "x", "OWNLOBBY_ALLOW_HOSTED_DB": HOSTED, "DATABASE_URL_TEST": "keep", "PATH": "keep"}
        removed = g.scrub_integration_env(env)
        self.assertEqual(set(env), {"DATABASE_URL_TEST", "PATH"})
        self.assertEqual(len(removed), 6)


class HostedOverrideIsReadOnly(unittest.TestCase):
    def test_override_reports_read_only(self):
        self.assertEqual(g.check_connection(HOSTED, env={"OWNLOBBY_ALLOW_HOSTED_DB": HOSTED}, argv=["x"], modules=set()), "read_only")
        self.assertIsNone(g.check_connection("localhost", env={}, argv=["x"], modules=set()))

    def test_reads_pass_and_writes_fail(self):
        for sql in ("SELECT 1", "  select * from t where a='delete'", "SHOW server_version", "BEGIN", "SET default_transaction_read_only = on",
                    "WITH x AS (SELECT 1) SELECT * FROM x", "EXPLAIN SELECT created_at, updated_at FROM t", "-- c\nSELECT 1"):
            g.assert_read_only_sql(sql)
        for sql in ("INSERT INTO t VALUES (1)", "update t set a=1", "DELETE FROM t", "DROP TABLE t", "TRUNCATE t",
                    "WITH d AS (DELETE FROM t RETURNING *) SELECT * FROM d", "/* x */ UPDATE t SET a=1", "ALTER TABLE t ADD c int",
                    "COPY t TO PROGRAM 'x'", "CREATE TABLE t(a int)", "SELECT 1; DROP TABLE t", ""):
            with self.assertRaises(g.HostedDatabaseRefused, msg=sql):
                g.assert_read_only_sql(sql)

    def test_backend_installs_the_read_only_wrapper(self):
        src = (ROOT / "deltacrown/db_backend/base.py").read_text(encoding="utf-8")
        self.assertIn("execute_wrappers.append(_read_only_wrapper)", src)
        self.assertIn("default_transaction_read_only", src)


class BackendWiring(unittest.TestCase):
    def test_scrub_runs_after_dotenv_in_runtime_settings(self):
        src = (ROOT / "deltacrown/settings.py").read_text(encoding="utf-8")
        self.assertLess(src.index("load_dotenv(dotenv_path"), src.index("scrub_integration_env()"))
        self.assertIn("is_test_context()", src)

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
