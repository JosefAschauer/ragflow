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
"""RC-357 U4 (design D5, pin 17): ``vision_quantization`` is a dataset-defaulted key. The create-time writer
(``_encode_vision_units`` -> ``create_vision_idx(quantization=vision_quantization(parser_config))``) takes its mode from
``_effective_vision_parser_config``, so the effective mode must be the one the route and retrieval read from the row.

Cells: dataset without the key + document int8 -> none; dataset null + document int8 -> none; dataset none + document
int8 -> none; no dataset config -> the document's (RC-269 rule unchanged)."""

import pytest

# Imported first, as in test_rc269_dataset_defaulted_keys.py: it installs the import stubs task_executor needs when this
# file runs alone (the umap/tensorflow chain).
from . import test_backfill_vision_frames_inv208  # noqa: F401
from rag.svr import task_executor
from rag.utils.vision_rag import vision_quantization

_OTHER = {"enable_vision_rag": True}  # makes the dataset config non-empty without naming the key


@pytest.mark.parametrize("kb, expected", [
    (dict(_OTHER), "none"),
    ({**_OTHER, "vision_quantization": None}, "none"),
    ({**_OTHER, "vision_quantization": "none"}, "none"),
], ids=["dataset-without-key", "dataset-null", "dataset-none"])
def test_17_the_dataset_entry_decides_the_create_time_mode(kb, expected):
    eff = task_executor._effective_vision_parser_config({"parser_config": {"vision_quantization": "int8"}, "kb_parser_config": kb})
    assert vision_quantization(eff) == expected == vision_quantization(kb)


@pytest.mark.parametrize("task", [{}, {"kb_parser_config": None}, {"kb_parser_config": {}}], ids=["absent", "none", "empty"])
def test_17_a_task_without_a_dataset_config_keeps_the_documents_mode(task):
    eff = task_executor._effective_vision_parser_config({"parser_config": {"vision_quantization": "int8"}, **task})
    assert vision_quantization(eff) == "int8"
