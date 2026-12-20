"""PostgreSQL backend that applies deltacrown.db_guard before every new connection."""
from django.db.backends.postgresql import base

from deltacrown.db_guard import check_connection


class DatabaseWrapper(base.DatabaseWrapper):
    def get_new_connection(self, conn_params):
        check_connection(conn_params.get("host"), conn_params.get("dbname") or conn_params.get("database"))
        return super().get_new_connection(conn_params)
