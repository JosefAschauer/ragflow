"""OBClient checks that gate the migration and its verification raise on a database error instead of answering."""

from unittest.mock import Mock

import pytest

from es_ob_migration.ob_client import OBClient


def _client(failing):
    client = OBClient.__new__(OBClient)
    client.client = Mock()
    getattr(client.client, failing).side_effect = RuntimeError("connection lost")
    return client


def test_count_rows_raises_on_error():
    # A failed count must not read as an empty table: verification would then match an empty ES index.
    with pytest.raises(RuntimeError):
        _client("perform_raw_text_sql").count_rows("t")


def test_table_exists_raises_on_error():
    # A failed check must not read as "absent": the fresh-start guard against an existing table would pass.
    with pytest.raises(RuntimeError):
        _client("check_table_exists").table_exists("t")
