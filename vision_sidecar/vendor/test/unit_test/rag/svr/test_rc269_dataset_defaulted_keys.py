"""RC-269: ingest, the query and the settings route agree on a dataset without ``vision_search_stages``.

The query (``rag/nlp/search.py``) and the settings route (``_effective_vision_stages``) read the dataset's
config and take a missing value as the default. The ingest overlay kept the document snapshot's value
instead, so a snapshot at 3 under a dataset without the key wrote the global vector that neither reader
knows about. The overlay now removes the snapshot's value for the keys a second reader defaults
(stages, toolkit). Record: docs/develop/audits/prodbug_round4_20261025/rc269_missing_stages_key_20261128.md.

Cells (dataset config shape x snapshot value x key class):
  D1 key None           x snapshot set   x defaulted  -> None, as the dataset stores it
  D2 key missing        x snapshot set   x defaulted  -> removed
  A1t the toolkit switch reads the same at ingest and in the query (a stored None is False, a missing key True)
  D3 key set            x snapshot set   x defaulted  -> dataset value          (RC-247 O1-O6)
  D4 no dataset config  x snapshot set   x defaulted  -> snapshot kept (absent, None, {})
  D5 key None / missing x snapshot set   x other key  -> snapshot kept          (RC-247 O7)
  D6 key missing        x snapshot unset x defaulted  -> stays unset
  A1 the three readers give the same stages for every dataset/snapshot shape
  A2 a parse under a dataset without the key writes no global vector although the snapshot says 3
"""

import asyncio
from pathlib import Path

import pytest

from . import test_backfill_vision_frames_inv208 as frames_t
from . import test_backfill_vision_structural_inv208 as b2_t
from .test_backfill_vision_structural_inv208 import env  # noqa: F401  (fixture)
from rag.svr import task_executor
from rag.utils import vision_rag
from rag.utils.vision_rag import VISION_GLOBAL_VECTOR_FIELD, vision_search_stages, vision_use_toolkit

# The pins' own lists, never the production sets. Snapshot values differ from the accessor defaults (2, True).
DEFAULTED = {"vision_search_stages": 3, "vision_use_toolkit": False,
             "vision_quantization": "int8"}  # RC-357 (D5): the create-time writer's mode follows the dataset row
OTHER = {"vision_pool_strategy": "gaussian", "vision_pool_max_rows": 64, "vision_autocrop": False,
         "vision_autocrop_threshold": 0.5, "vision_page_dpi": 200}
_OTHER_DATASET_KEY = {"vision_topk": 20}  # makes the dataset config non-empty without naming the key


def _overlay(snapshot: dict, **task) -> dict:
    return task_executor._effective_vision_parser_config({"parser_config": snapshot, **task})


def test_the_defaulted_keys_are_overlaid_keys():
    assert vision_rag.VISION_DATASET_DEFAULTED_KEYS == frozenset(DEFAULTED)
    assert vision_rag.VISION_DATASET_DEFAULTED_KEYS <= vision_rag.VISION_PARSER_CONFIG_KEYS


@pytest.mark.parametrize("key", sorted(DEFAULTED))
@pytest.mark.parametrize("dataset", ["none", "missing"])
def test_d1_d2_a_dataset_without_the_key_drops_the_snapshot_value(key, dataset):
    kb = {key: None, **_OTHER_DATASET_KEY} if dataset == "none" else dict(_OTHER_DATASET_KEY)
    cfg = _overlay({key: DEFAULTED[key]}, kb_parser_config=kb)
    # The dataset's entry is mirrored exactly: a stored None stays None, a missing key stays missing (sol r1:
    # ``vision_use_toolkit`` reads a stored None as False and a missing key as True).
    assert cfg.get(key) is None and (key in cfg) == (key in kb)
    assert vision_search_stages(cfg) == vision_search_stages(kb) == 2
    assert vision_use_toolkit(cfg) is vision_use_toolkit(kb)


@pytest.mark.parametrize("key, dataset_value", [("vision_search_stages", 2), ("vision_use_toolkit", True)])
def test_d3_a_dataset_value_still_wins(key, dataset_value):
    assert _overlay({key: DEFAULTED[key]}, kb_parser_config={key: dataset_value})[key] == dataset_value


@pytest.mark.parametrize("key", sorted(DEFAULTED))
@pytest.mark.parametrize("task", [{}, {"kb_parser_config": None}, {"kb_parser_config": {}}], ids=["absent", "none", "empty"])
def test_d4_a_task_without_a_dataset_config_keeps_the_snapshot(key, task):
    assert _overlay({key: DEFAULTED[key]}, **task)[key] == DEFAULTED[key]


@pytest.mark.parametrize("key", sorted(OTHER))
@pytest.mark.parametrize("dataset", ["none", "missing"])
def test_d5_the_other_keys_keep_the_snapshot_value(key, dataset):
    kb = {key: None, **_OTHER_DATASET_KEY} if dataset == "none" else dict(_OTHER_DATASET_KEY)
    assert _overlay({key: OTHER[key]}, kb_parser_config=kb)[key] == OTHER[key]


@pytest.mark.parametrize("key", sorted(DEFAULTED))
def test_d6_an_unset_key_stays_unset(key):
    assert key not in _overlay({"layout_recognize": "DeepDOC"}, kb_parser_config=dict(_OTHER_DATASET_KEY))


def _settings_route_stages():
    """``_effective_vision_stages`` of the dataset service, read from its source (the module needs the API stack)."""
    source = (Path(__file__).resolve().parents[4] / "api/apps/services/dataset_api_service.py").read_text(encoding="utf-8")
    start = source.index("def _effective_vision_stages(")
    namespace: dict = {}
    exec(source[start:source.index("\n\n\n", start)], namespace)  # noqa: S102 - the repository's own function
    return lambda cfg: namespace["_effective_vision_stages"](cfg, vision_search_stages)


@pytest.mark.parametrize("dataset_stages", ["missing", None, 2, 3, "x"])
@pytest.mark.parametrize("snapshot_stages", ["missing", 2, 3])
def test_a1_ingest_query_and_settings_route_read_the_same_stages(dataset_stages, snapshot_stages):
    kb = {"enable_vision_rag": True}
    if dataset_stages != "missing":
        kb["vision_search_stages"] = dataset_stages
    snapshot = {} if snapshot_stages == "missing" else {"vision_search_stages": snapshot_stages}
    ingest = vision_search_stages(_overlay(snapshot, kb_parser_config=kb))
    query = vision_search_stages(kb)  # rag/nlp/search.py reads the dataset's config
    settings_route = _settings_route_stages()(kb)
    assert ingest == query == settings_route


@pytest.mark.parametrize("dataset_toolkit", ["missing", None, True, False])
@pytest.mark.parametrize("snapshot_toolkit", ["missing", True, False])
def test_a1t_ingest_and_query_read_the_same_toolkit_switch(dataset_toolkit, snapshot_toolkit):
    kb = {"enable_vision_rag": True}
    if dataset_toolkit != "missing":
        kb["vision_use_toolkit"] = dataset_toolkit
    snapshot = {} if snapshot_toolkit == "missing" else {"vision_use_toolkit": snapshot_toolkit}
    assert vision_use_toolkit(_overlay(snapshot, kb_parser_config=kb)) is vision_use_toolkit(kb)


def test_a2_a_parse_under_a_dataset_without_stages_writes_no_global_vector(env, monkeypatch):  # noqa: F811
    task = {"type": "pdf", "parser_id": "naive", "doc_id": "doc", "kb_id": "kb", "tenant_id": "tenant", "name": "source.pdf",
            "language": "English", "parser_config": {"layout_recognize": "DeepDOC", "vision_search_stages": 3},
            "kb_parser_config": dict(_OTHER_DATASET_KEY)}
    points = asyncio.run(task_executor.build_vision_points(dict(task, from_page=0, to_page=12), frames_t._pdf(),
                                                           [dict(c) for c in b2_t._chunks()], b2_t._model(), b2_t._SPARSE))
    assert points
    assert all(VISION_GLOBAL_VECTOR_FIELD not in p for p in points)
