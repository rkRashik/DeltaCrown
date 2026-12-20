"""PostgreSQL backend that applies deltacrown.db_guard before every new connection."""
from django.db.backends.postgresql import base

from deltacrown.db_guard import assert_read_only_sql, check_connection


def _read_only_wrapper(execute, sql, params, many, context):
    assert_read_only_sql(sql)
    return execute(sql, params, many, context)


class DatabaseWrapper(base.DatabaseWrapper):
    _read_only = False

    def get_new_connection(self, conn_params):
        self._read_only = check_connection(
            conn_params.get("host"), conn_params.get("dbname") or conn_params.get("database")
        ) == "read_only"
        return super().get_new_connection(conn_params)

    def init_connection_state(self):
        super().init_connection_state()
        if self._read_only:  # hosted override: refuse writes client-side, plus a server-side default
            self.execute_wrappers.append(_read_only_wrapper)
            with self.cursor() as cursor:
                cursor.execute("SET default_transaction_read_only = on")
