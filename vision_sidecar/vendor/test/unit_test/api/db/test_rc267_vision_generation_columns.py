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
"""RC-267 U1 (invariant 291, N-B): the vision_generation columns are INT NOT NULL DEFAULT 0 in the database.

No live database: the DDL is rendered by peewee, the migration reads a fake ``get_columns`` and records SQL."""

import importlib.util
from pathlib import Path

import peewee
import pytest
from peewee import ColumnMetadata

from api.db import db_models
from common import settings

_SCRIPT = Path(__file__).resolve().parents[4] / "scripts" / "rc267_add_vision_generation_columns.py"


def _col(null=False, default="0"):
    return ColumnMetadata("vision_generation", "int", null, False, "task", default)


@pytest.mark.parametrize("model", [db_models.Knowledgebase, db_models.Task])
def test_create_table_ddl_carries_the_database_default(model):
    ctx = peewee.MySQLDatabase(None).get_sql_context()
    field = model._meta.fields["vision_generation"]
    assert ctx.sql(field.ddl(ctx)).query()[0] == "`vision_generation` INTEGER NOT NULL DEFAULT 0"
    assert field.default == 0


def test_the_column_list_names_both_tables():
    assert db_models.RC267_VISION_GENERATION_COLUMNS == (("knowledgebase", "vision_generation"), ("task", "vision_generation"))


def test_missing_column_is_added_with_one_explicit_alter():
    assert db_models.int_column_not_null_default_zero_statements("task", "vision_generation", None, True) == [
        "ALTER TABLE task ADD COLUMN vision_generation INTEGER NOT NULL DEFAULT 0"
    ]


def test_correct_column_needs_nothing():
    for default in ("0", "'0'::integer", "(0)"):
        assert db_models.int_column_not_null_default_zero_statements("task", "vision_generation", _col(default=default), True) == []


def test_mysql_column_without_default_gets_set_default():
    # The alter_db_add_column shape after playhouse add_not_null: NOT NULL, no DEFAULT.
    assert db_models.int_column_not_null_default_zero_statements("task", "vision_generation", _col(default=None), True) == [
        "ALTER TABLE task ALTER COLUMN vision_generation SET DEFAULT 0"
    ]


def test_mysql_wrong_default_is_repaired():
    assert db_models.int_column_not_null_default_zero_statements("task", "vision_generation", _col(default="5"), True) == [
        "ALTER TABLE task ALTER COLUMN vision_generation SET DEFAULT 0"
    ]


def test_mysql_nullable_column_is_filled_then_modified():
    assert db_models.int_column_not_null_default_zero_statements("task", "vision_generation", _col(null=True, default=None), True) == [
        "UPDATE task SET vision_generation = 0 WHERE vision_generation IS NULL",
        "ALTER TABLE task MODIFY COLUMN vision_generation INT NOT NULL DEFAULT 0",
    ]


def test_postgres_nullable_column_without_default():
    assert db_models.int_column_not_null_default_zero_statements("task", "vision_generation", _col(null=True, default=None), False) == [
        "UPDATE task SET vision_generation = 0 WHERE vision_generation IS NULL",
        "ALTER TABLE task ALTER COLUMN vision_generation SET NOT NULL",
        "ALTER TABLE task ALTER COLUMN vision_generation SET DEFAULT 0",
    ]


class _FakeDB:
    def __init__(self, columns):
        self.columns = columns
        self.executed = []

    def get_columns(self, table):
        return list(self.columns.get(table, []))

    def execute_sql(self, sql, params=None):
        self.executed.append(sql)
        if sql.startswith("SHOW CREATE TABLE"):
            raise RuntimeError("not mysql")
        table = sql.split()[2]
        if "ADD COLUMN" in sql:
            self.columns.setdefault(table, []).append(ColumnMetadata("vision_generation", "int", False, False, table, "0"))
        return None


def test_ensure_executes_unless_dry_run(monkeypatch):
    fake = _FakeDB({"task": []})
    monkeypatch.setattr(db_models, "DB", fake)
    monkeypatch.setattr(settings, "DATABASE_TYPE", "mysql")
    planned = db_models.ensure_int_column_not_null_default_zero("task", "vision_generation", dry_run=True)
    assert planned and fake.executed == []
    assert db_models.ensure_int_column_not_null_default_zero("task", "vision_generation") == planned
    assert fake.executed == planned


def test_migrate_db_ensures_both_columns(monkeypatch):
    seen = []
    monkeypatch.setattr(db_models, "ensure_int_column_not_null_default_zero", lambda t, c, dry_run=False: seen.append((t, c)) or [])
    for name in ("alter_db_add_column", "alter_db_column_type", "alter_db_rename_column", "alter_db_drop_index", "migrate",
                 "widen_model_reference_columns", "relax_gaussdb_empty_string_compatible_columns", "migrate_add_unique_email",
                 "migrate_model_type_names", "ensure_model_indexes"):
        monkeypatch.setattr(db_models, name, lambda *a, **k: None)
    monkeypatch.setattr(db_models.DatabaseMigrator, "__getitem__", classmethod(lambda cls, key: type("M", (), {"value": lambda db: None})), raising=False)
    monkeypatch.setattr(settings, "DATABASE_TYPE", "mysql")
    try:
        db_models.migrate_db()
    finally:
        import logging

        logging.disable(logging.NOTSET)
    assert seen == list(db_models.RC267_VISION_GENERATION_COLUMNS)


def _script():
    spec = importlib.util.spec_from_file_location("rc267_add_columns", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_script_dry_run_writes_nothing_and_reports_pending(monkeypatch):
    script = _script()
    fake = _FakeDB({"knowledgebase": [], "task": []})
    monkeypatch.setattr(db_models, "DB", fake)
    monkeypatch.setattr(settings, "DATABASE_TYPE", "mysql")
    report = script.run(fake, False, db_models.ensure_int_column_not_null_default_zero, db_models.RC267_VISION_GENERATION_COLUMNS, script.shape_is_int_not_null_default_zero)
    assert [s for s in fake.executed if not s.startswith("SHOW")] == []
    assert script.exit_status(report) == 2


def test_script_apply_adds_and_checks_after(monkeypatch):
    script = _script()
    fake = _FakeDB({"knowledgebase": [], "task": []})
    monkeypatch.setattr(db_models, "DB", fake)
    monkeypatch.setattr(settings, "DATABASE_TYPE", "mysql")
    report = script.run(fake, True, db_models.ensure_int_column_not_null_default_zero, db_models.RC267_VISION_GENERATION_COLUMNS, script.shape_is_int_not_null_default_zero)
    assert [c["ok"] for c in report["columns"]] == [True, True]
    assert script.exit_status(report) == 0


def test_script_apply_fails_when_the_default_is_still_missing(monkeypatch):
    script = _script()
    # An ALTER that "succeeds" but leaves no DEFAULT (the N-B failure): the after-check must catch it.
    fake = _FakeDB({"knowledgebase": [_col(default=None)], "task": [_col(default=None)]})
    fake.execute_sql = lambda sql, params=None: (_ for _ in ()).throw(RuntimeError("no show")) if sql.startswith("SHOW") else None
    monkeypatch.setattr(db_models, "DB", fake)
    monkeypatch.setattr(settings, "DATABASE_TYPE", "mysql")
    report = script.run(fake, True, db_models.ensure_int_column_not_null_default_zero, db_models.RC267_VISION_GENERATION_COLUMNS, script.shape_is_int_not_null_default_zero)
    assert [c["ok"] for c in report["columns"]] == [False, False]
    assert script.exit_status(report) == 1
