#
#  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
#
#  Licensed under the Apache License, Version 2.0 (the "License");
#  you may not use this file except in compliance with the License.
#  You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
#  Unless required by applicable law or agreed to in writing, software
#  distributed under the License is distributed on an "AS IS" BASIS,
#  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
#  See the License for the specific language governing permissions and
#  limitations under the License.
#
"""Fork (RC-166): unit tests cannot reach the configured database.

The unit tree runs in a container whose configured MySQL is production. On 2026-10-24 a mis-scoped mock let the real
wiki page writer commit rows there. This module blocks every database connection of the test process at two
independent layers:

- driver layer: ``pymysql``, ``psycopg2`` and ``mysql.connector`` refuse to connect;
- peewee layer: ``MySQLDatabase._connect`` hands out an offline connection that accepts one transaction-control
  statement at a time (so ``connection_context``/``atomic`` still work) and refuses every other statement.

Every refusal is recorded in ``VIOLATIONS``; the conftest fails the test (and the session) that produced one, even
when application code swallowed the error. Design: ``docs/develop/audits/rc166_test_isolation_20261117/design.md``.
"""

import importlib
import re
import sys

VIOLATIONS: list[str] = []

_TXN = re.compile(
    r"^\s*(BEGIN|START\s+TRANSACTION|COMMIT|ROLLBACK|SAVEPOINT\s+[^\s;]+|RELEASE\s+SAVEPOINT\s+[^\s;]+|ROLLBACK\s+TO\s+SAVEPOINT\s+[^\s;]+)\s*;?\s*$",
    re.IGNORECASE,
)


class DatabaseIsolationError(RuntimeError):
    """A unit test reached a database. Deliberately not a peewee or driver error, so no retry loop repeats it."""


def _app_caller() -> str:
    """The innermost application frame (not peewee, a driver, db_models or this module) that led here."""
    frame = sys._getframe(2)
    while frame is not None:
        path = frame.f_code.co_filename.replace("\\", "/")
        app = any(f"/{root}/" in path for root in ("api", "rag", "common", "agent", "deepdoc", "memory", "admin"))
        if app and not path.endswith(("db_models.py", "common_service.py", "_db_isolation.py")):
            return "/".join(path.split("/")[-3:]) + f":{frame.f_lineno} {frame.f_code.co_name}"
        frame = frame.f_back
    return "no application frame"


def _refuse(what: str):
    VIOLATIONS.append(f"{what} [from {_app_caller()}]")
    raise DatabaseIsolationError(f"unit test reached {what}")


def is_transaction_control(sql: str) -> bool:
    # One statement only: a savepoint name stops at ";", so "SAVEPOINT a;DELETE …" does not match.
    return bool(_TXN.match(sql or ""))


class _OfflineCursor:
    rowcount = 0
    description = None
    lastrowid = None

    def execute(self, sql, params=None):
        if is_transaction_control(sql):
            return 0
        _refuse(f"the configured database: {str(sql)[:80]}")

    def executemany(self, sql, params=None):
        _refuse(f"the configured database: {str(sql)[:80]}")

    def fetchone(self):
        return None

    def fetchall(self):
        return []

    def fetchmany(self, size=None):
        return []

    def close(self):
        return None

    def __iter__(self):
        return iter(())

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _OfflineConnection:
    server_version = "8.0.0-offline"
    open = True

    def cursor(self, *args, **kwargs):
        return _OfflineCursor()

    def ping(self, *args, **kwargs):
        return None

    def commit(self):
        return None

    def rollback(self):
        return None

    def close(self):
        self.open = False

    def autocommit(self, value=None):
        return None

    def get_server_info(self):
        return self.server_version


def _offline_connect(self):
    return _OfflineConnection()


def _driver_refuser(name):
    def refuse(*args, **kwargs):
        _refuse(f"a database driver: {name}")

    return refuse


def _refusing_init(name):
    def __init__(self, *args, **kwargs):
        _refuse(f"a database driver: {name}")

    return __init__


def install() -> None:
    """Install both layers. Idempotent."""
    import peewee

    if getattr(peewee.MySQLDatabase._connect, "_rc166_offline", False):
        return

    # Driver layer: the module functions and their aliases, plus the constructors an early ``from x import y``
    # would still reach.
    pymysql = importlib.import_module("pymysql")
    pymysql.connect = pymysql.Connect = pymysql.connections.connect = _driver_refuser("pymysql")
    pymysql.connections.Connection.__init__ = _refusing_init("pymysql")
    for mod_name, attrs in (("psycopg2", ("connect", "_connect")), ("mysql.connector", ("connect", "Connect"))):
        try:
            mod = importlib.import_module(mod_name)
        except ImportError:
            continue
        for attr in attrs:
            if not hasattr(mod, attr):
                raise RuntimeError(f"RC-166 guard: {mod_name}.{attr} is gone; update test/unit_test/_db_isolation.py")
            setattr(mod, attr, _driver_refuser(f"{mod_name}.{attr}"))

    # Peewee layer: every MySQL-protocol database (DB, OceanBase) gets the offline connection.
    _offline_connect._rc166_offline = True
    peewee.MySQLDatabase._connect = _offline_connect

    # A database imported before this point may hold a real pooled or open connection: drop it.
    db_models = sys.modules.get("api.db.db_models")
    if db_models is not None and getattr(db_models, "DB", None) is not None:
        db = db_models.DB
        close_all = getattr(db, "close_all", None)
        if close_all is not None:
            close_all()
        elif not db.is_closed():
            db.close()
