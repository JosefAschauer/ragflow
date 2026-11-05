#
#  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
#
#  Licensed under the Apache License, Version 2.0 (the "License");
#  you may not use this file except in compliance with the License.
#
"""Pin invariant 228 at the `wiki_commit_content` writer: a refused doc-store write is logged as a failure, like an
exception at that site, instead of passing as stored."""

import logging
from unittest.mock import MagicMock, patch

from api.db.services import file_commit_service


def _store_with(insert_answer):
    store = MagicMock()
    store.insert = MagicMock(return_value=insert_answer)
    return store


def test_a_refused_write_is_logged_as_a_failure(caplog):
    store = _store_with(["h1:missing_dense_vector"])
    with patch.object(file_commit_service, "WIKI_CONTENT_STORAGE", "es"), patch.object(
        file_commit_service.settings, "docStoreConn", store, create=True
    ), caplog.at_level(logging.ERROR):
        file_commit_service._store_content_after("kb1", "page body")
    (row,) = store.insert.call_args.args[0]
    assert row["compile_kwd"] == "wiki_commit_content" and row["available_int"] == 0
    assert any("ES insert failed" in r.getMessage() and r.exc_info for r in caplog.records)


def test_a_clean_write_logs_nothing(caplog):
    store = _store_with([])
    with patch.object(file_commit_service, "WIKI_CONTENT_STORAGE", "es"), patch.object(
        file_commit_service.settings, "docStoreConn", store, create=True
    ), caplog.at_level(logging.ERROR):
        kind, _location = file_commit_service._store_content_after("kb1", "page body")
    assert kind == "es"
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]
