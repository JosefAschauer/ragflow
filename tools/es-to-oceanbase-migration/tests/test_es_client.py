"""ESClient index discovery: no match is an empty list; any other error raises instead of reading as "no indices"."""

from unittest.mock import Mock

import pytest
from elasticsearch import NotFoundError

from es_ob_migration.es_client import ESClient


def _client(error):
    client = ESClient.__new__(ESClient)
    client.client = Mock()
    client.client.indices.get.side_effect = error
    return client


def test_list_ragflow_indices_raises_on_error():
    # A connection failure must not end `migrate` with "No ragflow_* indices found" and exit 0.
    with pytest.raises(ConnectionError):
        _client(ConnectionError("connection refused")).list_ragflow_indices()


def test_list_ragflow_indices_not_found_is_empty():
    assert _client(NotFoundError("no such index", Mock(), {})).list_ragflow_indices() == []
