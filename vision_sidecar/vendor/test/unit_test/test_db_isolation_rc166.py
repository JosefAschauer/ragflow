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
"""Fork (RC-166) pins: unit tests cannot reach the configured database.

Every pin that expects a refusal consumes its own record (``_expect_refusal``), so the autouse fixture only fails a
test for an unexpected refusal. Direct-driver pins connect only to 127.0.0.1:1, never to configured credentials, so
they cannot reach production even when a mutant removes the driver layer.
Design: docs/develop/audits/rc166_test_isolation_20261117/design.md.
"""

import contextlib
import sys

import peewee
import pytest

iso = sys.modules["_rc166_db_isolation"]


@contextlib.contextmanager
def _expect_refusal(fragment):
    before = len(iso.VIOLATIONS)
    with pytest.raises(iso.DatabaseIsolationError, match=fragment):
        yield
    assert len(iso.VIOLATIONS) > before, "the refusal was not recorded"
    del iso.VIOLATIONS[before:]


def _db():
    from api.db.db_models import DB

    return DB


def _mysql_twin():
    from api.db.db_models import RetryingPooledMySQLDatabase

    return RetryingPooledMySQLDatabase("rc166_twin", host="127.0.0.1", port=1, user="x", password="x")


def test_p1_select_on_db_is_refused():
    with _expect_refusal("configured database: SELECT 1"):
        _db().execute_sql("SELECT 1")


def test_p2_transaction_control_alone_is_offline():
    db = _db()
    before = len(iso.VIOLATIONS)
    with db.connection_context():
        pass
    with db.atomic():
        with db.atomic():  # nested: a quoted SAVEPOINT name
            pass
    with pytest.raises(ValueError):
        with db.atomic():
            raise ValueError("rollback path")
    assert iso.VIOLATIONS[before:] == []


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO rc166_t (a) VALUES (1)",
        "UPDATE rc166_t SET a = 2",
        "DELETE FROM rc166_t",
        "CREATE TABLE rc166_t (a INT)",
    ],
)
def test_p3_writes_and_ddl_are_refused(sql):
    with _expect_refusal("configured database"):
        _db().execute_sql(sql)


def test_p3_model_insert_is_refused():
    class RC166Row(peewee.Model):
        a = peewee.IntegerField()

        class Meta:
            database = _db()
            table_name = "rc166_row"

    with _expect_refusal("configured database: INSERT"):
        RC166Row.create(a=1)


@pytest.mark.parametrize("sql", ["BEGIN; DELETE FROM rc166_t", "SAVEPOINT s1;DELETE", "RELEASE SAVEPOINT s1;DROP"])
def test_p4_transaction_prefixed_multi_statement_is_refused(sql):
    db = _db()
    with db.connection_context():
        with _expect_refusal("configured database"):
            db.cursor().execute(sql)


def test_p5_pooled_reopen_stays_offline():
    db = _db()
    db.connect(reuse_if_open=True)
    db.close()  # back to the pool
    db.connect(reuse_if_open=True)
    assert isinstance(db.connection(), iso._OfflineConnection)
    with _expect_refusal("configured database: SELECT"):
        db.execute_sql("SELECT 2")
    db.close()


def test_p5_install_drops_a_real_pooled_connection(monkeypatch):
    # A connection pooled before the guard is dropped by install(); stage one by hand.
    db = _db()
    db.close_all()
    staged = iso._OfflineConnection()
    staged.real = True
    db._connections.append((0, 0, staged))
    db._in_use.clear()
    original = peewee.MySQLDatabase._connect
    monkeypatch.setattr(peewee.MySQLDatabase._connect, "_rc166_offline", False, raising=False)
    try:
        iso.install()
    finally:
        original._rc166_offline = True
    assert all(not getattr(c, "real", False) for _, _, c in db._connections)


def test_p6_second_mysql_instance_is_offline():
    twin = _mysql_twin()
    with _expect_refusal("configured database: SELECT"):
        twin.execute_sql("SELECT 3")


def test_p6_oceanbase_adapter_is_offline():
    from api.db.db_models import RetryingPooledOceanBaseDatabase

    ob = RetryingPooledOceanBaseDatabase("rc166_ob", host="127.0.0.1", port=1, user="x", password="x")
    with _expect_refusal("configured database: SELECT"):
        ob.execute_sql("SELECT 4")


def test_p7_direct_pymysql_is_refused():
    import pymysql
    from pymysql.connections import Connection

    with _expect_refusal("pymysql"):
        pymysql.connect(host="127.0.0.1", port=1, user="x", password="x", connect_timeout=1)
    with _expect_refusal("pymysql"):
        Connection(host="127.0.0.1", port=1, user="x", password="x", connect_timeout=1)


def test_p7_direct_psycopg2_and_mysql_connector_are_refused():
    psycopg2 = pytest.importorskip("psycopg2")
    with _expect_refusal("psycopg2"):
        psycopg2.connect(host="127.0.0.1", port=1, user="x", password="x", connect_timeout=1)
    connector = pytest.importorskip("mysql.connector")
    with _expect_refusal("mysql.connector"):
        connector.connect(host="127.0.0.1", port=1, user="x", password="x", connection_timeout=1)


def test_p8_postgres_adapter_reaches_the_blocked_driver():
    from playhouse.pool import PooledPostgresqlDatabase

    pg = PooledPostgresqlDatabase("rc166_pg", host="127.0.0.1", port=1, user="x", password="x")
    with _expect_refusal("psycopg2"):
        pg.execute_sql("SELECT 5")


def _root_conftest_fixture(request):
    for plugin in request.config.pluginmanager.get_plugins():
        fixture = getattr(plugin, "_rc166_no_database_access", None)
        if fixture is not None:
            return getattr(fixture, "__wrapped__", None) or getattr(fixture, "__pytest_wrapped__").obj
    raise AssertionError("the RC-166 autouse fixture is not registered")


def test_p9_swallowed_refusal_fails_the_test(request):
    # Drive the real conftest fixture around a real refusal that application code swallows.
    gen = _root_conftest_fixture(request)()
    next(gen)
    before = len(iso.VIOLATIONS)
    try:
        _db().execute_sql("INSERT INTO rc166_t (a) VALUES (1)")
    except Exception:  # noqa: BLE001 - the application-side swallow under test
        pass
    try:
        with pytest.raises(pytest.fail.Exception, match="RC-166: this test reached a database"):
            next(gen)
    finally:
        del iso.VIOLATIONS[before:]


def test_p10_sqlite_is_unaffected():
    db = peewee.SqliteDatabase(":memory:")
    before = len(iso.VIOLATIONS)
    db.connect()
    db.execute_sql("CREATE TABLE t (a INT)")
    db.execute_sql("INSERT INTO t VALUES (1)")
    assert db.execute_sql("SELECT a FROM t").fetchone() == (1,)
    db.close()
    assert iso.VIOLATIONS[before:] == []
