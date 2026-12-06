#
#  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
#
#  Licensed under the Apache License, Version 2.0 (the "License");
#  you may not use this file except in compliance with the License.
#  You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
"""Lifecycle barriers around a failed or canceled parse."""

import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest

from common.constants import TaskStatus


_SOURCE = Path(__file__).resolve().parents[5] / "api" / "apps" / "services" / "document_api_service.py"
_SPEC = importlib.util.spec_from_file_location("document_api_service_lifecycle", _SOURCE)
document_api_service = importlib.util.module_from_spec(_SPEC)
assert _SPEC and _SPEC.loader
_SPEC.loader.exec_module(document_api_service)


@pytest.mark.parametrize("run", [TaskStatus.FAIL.value, TaskStatus.CANCEL.value])
def test_reparse_refuses_terminal_document_while_cleanup_task_rows_remain(monkeypatch, run):
    """A terminal document is not safe to reparse until its purge barrier has
    removed task rows.  Otherwise a new parse can race the prior final sweep.
    """
    doc = SimpleNamespace(id="doc-1", kb_id="kb-1", run=run)
    updates = []

    monkeypatch.setattr(
        document_api_service.TaskService,
        "query",
        lambda **_kwargs: [SimpleNamespace(id="old-page-task")],
    )
    # C3 (invariant 317): the reset's first write is update_by_id_in_transaction plus the row delete, after the
    # lease flag; none of them may run for a refused reset.
    for name in ("update_by_id", "update_by_id_in_transaction", "delete_task_rows_in_transaction", "flag_lease_holder_for_reparse"):
        monkeypatch.setattr(
            document_api_service.DocumentService,
            name,
            lambda *args, _name=name, **kwargs: updates.append((_name, args, kwargs)),
        )

    result = document_api_service.reset_document_for_reparse(doc, "tenant-1")

    assert result["message"] == "Document doc-1: the prior parse is still active or being cleaned; stop it and wait before reparsing."
    assert updates == []
