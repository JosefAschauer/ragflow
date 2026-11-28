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
"""Invariant 254 (RC-233 + RC-237 (a)/(b)): the coverage routes' Auto contract.

Contract: GET /datasets/<id>/coverage without ``symbol_map`` answers the run of
the map the dataset's Auto resolution names (never another map's run); every
coverage read checks access first with a read that raises instead of denying;
a failed detection read is never taken for "no domain"; every blocking read
runs off the event loop under a process-wide bound, shielded from request
cancellation. Design: docs/develop/audits/prodbug_round4_20261025/design_RC233_237.md.

The route module is loaded from source (``RC233_COVERAGE_API`` overrides the
path, which the mutation kit uses); ``thread_pool_exec`` runs for real.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import sys
import threading
import time
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

import api.db.services.vision_pipeline as _REAL_VP  # before the env fixture stubs the name
from api.db import TenantPermission
from common.constants import StatusEnum

REPO = Path(__file__).resolve().parents[5]
SOURCE = Path(os.environ.get("RC233_COVERAGE_API") or REPO / "api" / "apps" / "restful_apis" / "coverage_api.py")

READ_FAILURE = "Symbol-domain detection could not read the dataset's settings or documents. Try again."
CONFIG_UNREADABLE = "Symbol-domain detection cannot read this dataset's parser_config: it cannot be parsed as a JSON object."
KNOWN = {"tcm", "music", "astro"}
MAPS = {"tcm": Path("/maps/tcm.json"), "music": Path("/maps/music.json")}
ZERO_REASON = (
    "No symbol map resolves for this dataset. Set the dataset's parser_config.symbol_domain "
    "or apply a 'domain' meta field. Available maps: ['music', 'tcm']"
)


CURRENT_USER = SimpleNamespace(id="t-1")


class _PassthroughManager:
    def route(self, *_args, **_kwargs):
        return lambda func: func


class _Field:
    def __init__(self, name):
        self.name = name

    def __eq__(self, other):  # peewee-style expression: (field, value)
        return (self.name, other)

    __hash__ = object.__hash__


class Store:
    """The DB, doc-meta and doc-store state one test sees."""

    def __init__(self):
        self.rows: dict[str, object] = {}
        self.row_error: BaseException | None = None  # dataset row read (U1 step 1 / named POST)
        self.access_error: BaseException | None = None  # U3 row read
        self.joined: dict[str, list[str]] = {}
        self.joined_error: BaseException | None = None
        self.metas: dict[str, dict] = {}
        self.meta_error: BaseException | None = None
        self.health_error: BaseException | None = None
        self.config_undecodable = False  # the stored parser_config is not JSON
        self.calls: dict[str, int] = {}
        self.gate: threading.Event | None = None  # blocks the U1 row read while set up
        self.gate_entered = threading.Event()
        self.lock = threading.Lock()
        self.active = 0
        self.max_active = 0

    def hit(self, name):
        with self.lock:
            self.calls[name] = self.calls.get(name, 0) + 1

    def row(self, dataset_id):
        self.hit("row")
        with self.lock:
            self.active += 1
            self.max_active = max(self.max_active, self.active)
        try:
            if self.gate is not None:
                self.gate_entered.set()
                assert self.gate.wait(10), "gate never released"
            if self.row_error is not None:
                raise self.row_error
            return self.rows.get(dataset_id)
        finally:
            with self.lock:
                self.active -= 1


def _kb_model(store: Store):
    class _Query:
        def __init__(self, fields):
            self.cond = None
            self.fields = {f.name for f in fields}

        def where(self, cond):
            self.cond = cond
            return self

        def first(self):
            store.hit("access_row")
            if store.access_error is not None:
                raise store.access_error
            # Like peewee: a read that loads parser_config decodes it (sol r1 F5).
            if store.config_undecodable and (not self.fields or "parser_config" in self.fields):
                raise json.JSONDecodeError("Expecting value", "{bad", 1)
            row = store.rows.get(self.cond[1])
            if row is None:
                return None
            # U3 selects only these columns; parser_config is never loaded.
            return SimpleNamespace(id=row.id, tenant_id=row.tenant_id, status=row.status, permission=row.permission)

    class Knowledgebase:
        id = _Field("id")
        tenant_id = _Field("tenant_id")
        status = _Field("status")
        permission = _Field("permission")

        parser_config = _Field("parser_config")

        @staticmethod
        def get_or_none(cond):
            if store.config_undecodable:
                raise json.JSONDecodeError("Expecting value", "{bad", 1)
            return store.row(cond[1])

        @staticmethod
        def select(*fields):
            return _Query(fields)

    return Knowledgebase


def _kb(dataset_id="kb-1", tenant_id="t-1", *, parser_config=None, status=StatusEnum.VALID.value, permission=TenantPermission.ME.value):
    return SimpleNamespace(
        id=dataset_id,
        tenant_id=tenant_id,
        status=status,
        permission=permission,
        parser_config={} if parser_config is None else parser_config,
    )


def _known_symbol_domains(values, lexicon=None):
    out = set()
    if isinstance(values, str):
        values = [values]
    if isinstance(values, (list, set, tuple)):
        for v in values:
            if isinstance(v, str) and v.strip().lower() in KNOWN:
                out.add(v.strip().lower())
    return out


def _stub(monkeypatch, name, **attrs):
    mod = ModuleType(name)
    for key, value in attrs.items():
        setattr(mod, key, value)
    monkeypatch.setitem(sys.modules, name, mod)
    return mod


def _json_result(code=0, message="success", data=None):
    return {"code": int(code), "message": message, "data": data}


def _error_data_result(message="Sorry! Data missing!", code=102):
    return {"code": int(code), "message": message}


def _server_error_response(exc):
    # The real helper maps any text containing "not_found" to 102 (terminal).
    return {"code": 102 if "not_found" in repr(exc) else 100, "message": repr(exc), "server_error_response": True}


@pytest.fixture
def env(monkeypatch):
    store = Store()
    # add_tenant_id_to_kwargs (real) sets tenant_id from api.apps.current_user.
    _stub(monkeypatch, "api.apps", login_required=lambda func: func, current_user=CURRENT_USER, __path__=[])
    _stub(monkeypatch, "api.apps.restful_apis", __path__=[])
    _stub(monkeypatch, "api.apps.restful_apis.chunk_api", _resolve_kb_embedding_model_config=lambda kb: {})
    _stub(monkeypatch, "api.db.services.llm_service", LLMBundle=object)
    _stub(monkeypatch, "rag.app.tag", label_question=None)
    _stub(
        monkeypatch,
        "api.db.services.vision_pipeline",
        known_symbol_domains=_known_symbol_domains,
        get_symbol_lexicon=lambda: SimpleNamespace(known_domains=set(KNOWN), listing_errors=[]),
    )
    spec = importlib.util.spec_from_file_location("coverage_api_rc233", SOURCE)
    cov = importlib.util.module_from_spec(spec)
    cov.manager = _PassthroughManager()
    spec.loader.exec_module(cov)

    def _meta(kb_ids):
        store.hit("meta")
        if store.meta_error is not None:
            raise store.meta_error
        return store.metas.get(kb_ids[0], {})

    def _health():
        store.hit("health")
        if store.health_error is not None:
            raise store.health_error
        return {"status": "green"}

    def _joined(user_id):
        store.hit("joined")
        if store.joined_error is not None:
            raise store.joined_error
        return [{"tenant_id": t} for t in store.joined.get(user_id, [])]

    class _NoDB:
        @staticmethod
        def connection_context():
            from contextlib import nullcontext

            return nullcontext()

    started = []

    async def _run_job(key, kb, tenant_id, vocab_path):
        started.append((key, kb, vocab_path))

    monkeypatch.setattr(cov, "Knowledgebase", _kb_model(store))
    monkeypatch.setattr(cov, "DB", _NoDB)
    monkeypatch.setattr(cov, "DocMetadataService", SimpleNamespace(get_flatted_meta_by_kbs=_meta))
    monkeypatch.setattr(cov, "TenantService", SimpleNamespace(get_joined_tenants_by_user_id=_joined))
    monkeypatch.setattr(cov, "settings", SimpleNamespace(docStoreConn=SimpleNamespace(health=_health)))
    monkeypatch.setattr(cov, "_available_symbol_maps", lambda: dict(MAPS))
    monkeypatch.setattr(cov, "get_json_result", _json_result)
    monkeypatch.setattr(cov, "get_error_data_result", _error_data_result)
    monkeypatch.setattr(cov, "server_error_response", _server_error_response)
    monkeypatch.setattr(cov, "_run_coverage_job", _run_job)
    return SimpleNamespace(cov=cov, store=store, started=started)


def _get(e, symbol_map="", dataset_id="kb-1", tenant_id="t-1"):
    CURRENT_USER.id = tenant_id
    e.cov.request = SimpleNamespace(args={"symbol_map": symbol_map} if symbol_map else {})
    return e.cov.get_coverage(dataset_id=dataset_id)


def _post(e, symbol_map="", dataset_id="kb-1", tenant_id="t-1"):
    async def _body(silent=True):
        return {"symbol_map": symbol_map} if symbol_map else {}

    CURRENT_USER.id = tenant_id
    e.cov.request = SimpleNamespace(get_json=_body)
    return e.cov.start_coverage(dataset_id=dataset_id)


def _job(symbol_map, started_at, status="done"):
    job = {"status": status, "done": 1, "total": 1, "symbol_map": symbol_map, "started_at": started_at, "finished_at": None}
    if status == "done":
        job["result"] = {"summary": {"absent": 0, "weak": 0, "covered": 1}, "buckets": {}, "total": 1, "vocabulary_gaps": {}}
    return job


def _run(coro):
    return asyncio.run(coro)


# ---------------------------------------------------------------- GET, Auto


def test_p_s3_auto_answers_the_resolved_maps_run_not_the_newest(env):
    env.store.rows["kb-1"] = _kb(parser_config={"symbol_domain": "tcm"})
    env.cov._COVERAGE_JOBS[("t-1", "kb-1", "tcm")] = _job("tcm", 10)
    env.cov._COVERAGE_JOBS[("t-1", "kb-1", "music")] = _job("music", 20)
    out = _run(_get(env))
    assert out["code"] == 0
    assert out["data"]["symbol_map"] == "tcm"
    assert out["data"]["status"] == "done"
    assert out["data"]["started_at"] == 10


def test_p_s4_auto_without_its_run_names_the_map(env):
    env.store.rows["kb-1"] = _kb(parser_config={"symbol_domain": "music"})
    env.cov._COVERAGE_JOBS[("t-1", "kb-1", "tcm")] = _job("tcm", 10)
    out = _run(_get(env))
    assert out == {"code": 0, "message": "success", "data": {"status": "none", "symbol_map": "music"}}


def test_p_s5_zero_domains_answers_the_reason_not_another_run(env):
    env.store.rows["kb-1"] = _kb()
    env.cov._COVERAGE_JOBS[("t-1", "kb-1", "tcm")] = _job("tcm", 10)
    out = _run(_get(env))
    assert out["data"] == {"status": "none", "auto_error": ZERO_REASON}


def test_p_s6_two_domains_answer_the_multiple_reason(env):
    env.store.rows["kb-1"] = _kb(parser_config={"symbol_domain": ["tcm", "music"]})
    out = _run(_get(env))
    assert out["data"] == {
        "status": "none",
        "auto_error": "Dataset resolves multiple symbol domains ['music', 'tcm']; pass an explicit symbol_map.",
    }


def test_p_s1_named_read_returns_that_maps_job_without_auto(env):
    env.store.rows["kb-1"] = _kb(parser_config={"symbol_domain": "tcm"})
    env.cov._COVERAGE_JOBS[("t-1", "kb-1", "music")] = _job("music", 20)
    out = _run(_get(env, "music"))
    assert out["data"]["symbol_map"] == "music"
    assert env.store.calls.get("row", 0) == 0  # no U1 for a named read


def test_p_s2_named_read_without_a_job(env):
    env.store.rows["kb-1"] = _kb()
    out = _run(_get(env, "music"))
    assert out == {"code": 0, "message": "success", "data": {"status": "none"}}


def test_p_s9b_empty_column_reads_as_no_config_and_meta_resolves(env):
    # JSONField loads SQL NULL and "" as {} (api/db/db_models.py python_value).
    env.store.rows["kb-1"] = _kb(parser_config={})
    env.store.metas["kb-1"] = {"domain": {"music": ["d1"]}}
    out = _run(_get(env))
    assert out["data"] == {"status": "none", "symbol_map": "music"}


@pytest.mark.parametrize("stored", [[1], "x", [], 0, False, None], ids=["list1", "str", "emptylist", "zero", "false", "null"])
def test_p_s9_non_object_parser_config_is_permanent_config_unreadable(env, stored):
    row = _kb()
    row.parser_config = stored
    env.store.rows["kb-1"] = row
    env.store.metas["kb-1"] = {"domain": {"tcm": ["d1"]}}
    out = _run(_get(env))
    assert out["data"] == {"status": "none", "auto_error": CONFIG_UNREADABLE}


def test_p_s10_undecodable_parser_config_is_permanent_config_unreadable(env):
    env.store.rows["kb-1"] = _kb()
    # U3 never loads parser_config, so access passes; a full-row U3 read would raise.
    env.store.config_undecodable = True
    out = _run(_get(env))
    assert out["data"] == {"status": "none", "auto_error": CONFIG_UNREADABLE}


def test_p_s7b_failed_row_read_is_transient_not_the_meta_map(env):
    env.store.rows["kb-1"] = _kb()
    env.store.row_error = RuntimeError("db gone")
    env.store.metas["kb-1"] = {"domain": {"music": ["d1"]}}
    env.cov._COVERAGE_JOBS[("t-1", "kb-1", "music")] = _job("music", 20)
    out = _run(_get(env))
    assert out["data"] == {"status": "none", "auto_error": READ_FAILURE, "auto_ready": False}


def test_p_s8_store_outage_after_an_empty_meta_read_is_transient(env):
    env.store.rows["kb-1"] = _kb()
    env.store.health_error = ConnectionError("refused")
    env.cov._COVERAGE_JOBS[("t-1", "kb-1", "tcm")] = _job("tcm", 10)
    out = _run(_get(env))
    assert out["data"] == {"status": "none", "auto_error": READ_FAILURE, "auto_ready": False}


def test_p_s8p_store_outage_after_a_partial_meta_read_is_transient(env):
    # Page 1 held 'tcm'; page 2 met the outage and read as the end of the data.
    env.store.rows["kb-1"] = _kb()
    env.store.metas["kb-1"] = {"domain": {"tcm": ["d1"]}}
    env.store.health_error = ConnectionError("refused")
    out = _run(_get(env))
    assert out["data"] == {"status": "none", "auto_error": READ_FAILURE, "auto_ready": False}


def test_p_s8n_unprobeable_store_is_not_a_failure(env):
    env.store.rows["kb-1"] = _kb()
    env.store.metas["kb-1"] = {"domain": {"tcm": ["d1"]}}
    env.store.health_error = NotImplementedError()
    out = _run(_get(env))
    assert out["data"] == {"status": "none", "symbol_map": "tcm"}


def test_configured_domain_skips_the_meta_read_and_the_probe(env):
    env.store.rows["kb-1"] = _kb(parser_config={"symbol_domain": "tcm"})
    env.store.health_error = ConnectionError("refused")
    out = _run(_get(env))
    assert out["data"] == {"status": "none", "symbol_map": "tcm"}
    assert env.store.calls.get("meta", 0) == 0 and env.store.calls.get("health", 0) == 0


def test_failed_meta_read_that_raises_is_transient(env):
    env.store.rows["kb-1"] = _kb()
    env.store.meta_error = RuntimeError("meta gone")
    out = _run(_get(env))
    assert out["data"]["auto_ready"] is False


# ---------------------------------------------------------------- GET access


@pytest.mark.parametrize("symbol_map", ["", "tcm"], ids=["auto", "named"])
def test_p_s7_failed_access_read_is_code_100_not_a_denial(env, symbol_map):
    env.store.rows["kb-1"] = _kb()
    env.store.access_error = RuntimeError("lookup not_found in pool")
    out = _run(_get(env, symbol_map))
    assert out["code"] == 100
    assert "server_error_response" not in out
    assert out["message"] == repr(env.store.access_error)


def test_p_s7c_failed_joined_tenants_read_is_code_100(env):
    env.store.rows["kb-1"] = _kb(tenant_id="owner", permission=TenantPermission.TEAM.value)
    env.store.joined_error = RuntimeError("db gone")
    out = _run(_get(env))
    assert out["code"] == 100


@pytest.mark.parametrize("symbol_map", ["", "tcm"], ids=["auto", "named"])
def test_p_s11_other_tenants_private_dataset_is_denied_before_any_read(env, symbol_map):
    env.store.rows["kb-1"] = _kb(tenant_id="owner", parser_config={"symbol_domain": "tcm"})
    env.cov._COVERAGE_JOBS[("t-1", "kb-1", "tcm")] = _job("tcm", 10)
    out = _run(_get(env, symbol_map))
    assert out == {"code": 102, "message": "You don't own the dataset kb-1."}
    assert env.store.calls.get("row", 0) == 0  # resolver never ran


def test_p_s11b_former_team_member_no_longer_reads_a_stored_job(env):
    env.store.rows["kb-1"] = _kb(tenant_id="owner", permission=TenantPermission.TEAM.value, parser_config={"symbol_domain": "tcm"})
    env.store.joined["t-1"] = []
    env.cov._COVERAGE_JOBS[("t-1", "kb-1", "tcm")] = _job("tcm", 10)
    out = _run(_get(env, "tcm"))
    assert out["code"] == 102


def test_p_s12_team_member_reads(env):
    env.store.rows["kb-1"] = _kb(tenant_id="owner", permission=TenantPermission.TEAM.value, parser_config={"symbol_domain": "tcm"})
    env.store.joined["t-1"] = ["owner"]
    out = _run(_get(env))
    assert out["data"] == {"status": "none", "symbol_map": "tcm"}


def test_unexpected_get_exception_is_code_100_never_server_error_response(env, monkeypatch):
    env.store.rows["kb-1"] = _kb(parser_config={"symbol_domain": "tcm"})
    env.cov._COVERAGE_JOBS[("t-1", "kb-1", "tcm")] = _job("tcm", 10)

    def _boom(_job):
        raise RuntimeError("x not_found y")

    monkeypatch.setattr(env.cov, "_job_answer", _boom)
    out = _run(_get(env))
    assert out["code"] == 100 and "server_error_response" not in out


# ---------------------------------------------------------------- POST


def test_p_s13a_post_failed_access_read_is_code_100(env):
    env.store.rows["kb-1"] = _kb()
    env.store.access_error = RuntimeError("db gone")
    out = _run(_post(env, "tcm"))
    assert out["code"] == 100 and "don't own" not in out["message"]
    assert env.started == []


def test_p_s13b_post_failed_joined_tenants_read_is_code_100(env):
    env.store.rows["kb-1"] = _kb(tenant_id="owner", permission=TenantPermission.TEAM.value)
    env.store.joined_error = RuntimeError("db gone")
    out = _run(_post(env, "tcm"))
    assert out["code"] == 100 and env.started == []


def test_p_s13c_named_post_failed_row_read_is_code_100(env):
    env.store.rows["kb-1"] = _kb()
    env.store.row_error = RuntimeError("db gone")
    out = _run(_post(env, "tcm"))
    assert out["code"] == 100 and out["message"] == repr(env.store.row_error)
    assert env.started == []


def test_p_s13c_auto_post_failed_row_read_is_102_read_failure(env):
    env.store.rows["kb-1"] = _kb()
    env.store.row_error = RuntimeError("db gone")
    out = _run(_post(env))
    assert out == {"code": 102, "message": READ_FAILURE}
    assert env.started == []


def test_p_s13d_post_auto_store_probe_failure_starts_nothing(env):
    env.store.rows["kb-1"] = _kb()
    env.store.metas["kb-1"] = {"domain": {"tcm": ["d1"]}}
    env.store.health_error = ConnectionError("refused")
    out = _run(_post(env))
    assert out == {"code": 102, "message": READ_FAILURE}
    assert env.started == []


def test_p_s14_post_auto_row_read_failure_never_runs_the_meta_map(env):
    env.store.rows["kb-1"] = _kb()
    env.store.row_error = RuntimeError("db gone")
    env.store.metas["kb-1"] = {"domain": {"music": ["d1"]}}
    out = _run(_post(env))
    assert out == {"code": 102, "message": READ_FAILURE}
    assert env.started == []


def test_p_s10p_named_post_undecodable_config_is_config_unreadable(env):
    env.store.rows["kb-1"] = _kb()
    env.store.config_undecodable = True
    out = _run(_post(env, "tcm"))
    assert out == {"code": 102, "message": CONFIG_UNREADABLE}


def test_p_s10p_named_post_non_dict_config_still_runs(env):
    row = _kb()
    row.parser_config = []
    env.store.rows["kb-1"] = row
    out = _run(_post(env, "tcm"))
    assert out["code"] == 0 and out["data"]["symbol_map"] == "tcm"
    assert len(env.started) == 1


def test_p_s15_post_auto_config_is_102_config_unreadable(env):
    row = _kb()
    row.parser_config = "x"
    env.store.rows["kb-1"] = row
    out = _run(_post(env))
    assert out == {"code": 102, "message": CONFIG_UNREADABLE}
    assert env.started == []


def test_p_s16_post_auto_zero_answers_the_new_text(env):
    env.store.rows["kb-1"] = _kb()
    out = _run(_post(env))
    assert out == {"code": 102, "message": ZERO_REASON}


def test_p_s16b_post_auto_one_candidate_starts_once(env):
    env.store.rows["kb-1"] = _kb(parser_config={"symbol_domain": "tcm"})

    async def _twice():
        first = await _post(env)
        await asyncio.sleep(0)
        second = await _post(env)
        return first, second

    first, second = _run(_twice())
    assert first["data"] == {"status": "running", "done": 0, "total": 0, "symbol_map": "tcm"}
    assert second["data"]["status"] == "running"
    assert len(env.started) == 1
    (key, kb, path), = env.started
    assert key == ("t-1", "kb-1", "tcm") and kb is env.store.rows["kb-1"] and path == MAPS["tcm"]


def test_p_s16c_post_auto_several_candidates(env):
    env.store.rows["kb-1"] = _kb(parser_config={"symbol_domain": ["tcm", "music"]})
    out = _run(_post(env))
    assert out == {"code": 102, "message": "Dataset resolves multiple symbol domains ['music', 'tcm']; pass an explicit symbol_map."}


def test_p_s17_post_named_unknown_and_known_map(env):
    env.store.rows["kb-1"] = _kb()
    env.store.health_error = ConnectionError("must not be probed")
    out = _run(_post(env, "nope"))
    assert out == {"code": 102, "message": "Unknown symbol_map 'nope'. Available: ['music', 'tcm']"}
    out = _run(_post(env, "music"))
    assert out["code"] == 0 and out["data"]["symbol_map"] == "music"
    assert env.store.calls.get("meta", 0) == 0 and env.store.calls.get("health", 0) == 0


def test_post_named_missing_dataset(env):
    # Access passed on another read; the row vanished between the reads.
    env.store.rows["kb-1"] = _kb()

    def _row(dataset_id):
        return None

    env.cov._read_dataset_row = _row
    out = _run(_post(env, "tcm"))
    assert out == {"code": 102, "message": "Dataset not found."}


def test_post_unexpected_exception_is_code_100(env, monkeypatch):
    env.store.rows["kb-1"] = _kb()

    def _boom():
        raise RuntimeError("x not_found y")

    monkeypatch.setattr(env.cov, "_available_symbol_maps", _boom)
    out = _run(_post(env, "tcm"))
    assert out["code"] == 100 and "server_error_response" not in out


# ---------------------------------------------------------------- off-loop reads


def test_p_sf1_concurrent_auto_reads_of_one_key_share_one_resolution(env):
    env.store.rows["kb-1"] = _kb(parser_config={"symbol_domain": "tcm"})
    env.store.gate = threading.Event()

    held = []

    async def _two_checked():
        a = asyncio.ensure_future(_get(env))
        b = asyncio.ensure_future(_get(env))
        while not env.store.gate_entered.is_set():
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.05)
        # The detached reads are held strongly while they run (sol r1 F6).
        held.append(env.cov._AUTO_FLIGHTS[("t-1", "kb-1")] in env.cov._COVERAGE_READS)
        env.store.gate.set()
        return await asyncio.gather(a, b)

    a, b = _run(_two_checked())
    assert held == [True]
    assert a["data"] == b["data"] == {"status": "none", "symbol_map": "tcm"}
    assert env.store.calls["row"] == 1
    assert env.cov._AUTO_FLIGHTS == {}
    assert env.cov._COVERAGE_READS == set()


def test_p_f1_post_joining_a_flight_starts_with_the_flights_map_path(env, monkeypatch):
    """Sol r1 F1: the vocab path comes from the listing that resolved the name,
    so a POST joining a flight never looks the name up in another listing (a
    KeyError there left a 'running' job with no task forever)."""
    env.store.rows["kb-1"] = _kb(parser_config={"symbol_domain": "tcm"})
    env.store.gate = threading.Event()

    async def _scenario():
        first = asyncio.ensure_future(_get(env))
        while not env.store.gate_entered.is_set():
            await asyncio.sleep(0.01)
        monkeypatch.setattr(env.cov, "_available_symbol_maps", lambda: {"music": MAPS["music"]})
        post = asyncio.ensure_future(_post(env))
        await asyncio.sleep(0.05)
        env.store.gate.set()
        return await first, await post

    first, post = _run(asyncio.wait_for(_scenario(), 20))
    assert first["data"] == {"status": "none", "symbol_map": "tcm"}
    assert post["code"] == 0 and post["data"]["symbol_map"] == "tcm"
    (key, _kb_row, path), = env.started
    assert key == ("t-1", "kb-1", "tcm") and path == MAPS["tcm"]


def test_p_f2_map_listing_runs_off_the_loop_and_its_failure_is_transient(env, monkeypatch):
    """Sol r1 F2/F3: the Auto map listing is a read like the others."""
    env.store.rows["kb-1"] = _kb(parser_config={"symbol_domain": "tcm"})
    threads = []

    def _listing():
        threads.append(threading.current_thread() is threading.main_thread())
        return dict(MAPS)

    monkeypatch.setattr(env.cov, "_available_symbol_maps", _listing)
    assert _run(_get(env))["data"] == {"status": "none", "symbol_map": "tcm"}
    assert _run(_post(env, "music"))["code"] == 0
    assert threads == [False, False]

    def _broken():
        raise PermissionError("/config/symbol_maps")

    monkeypatch.setattr(env.cov, "_available_symbol_maps", _broken)
    assert _run(_get(env))["data"] == {"status": "none", "auto_error": READ_FAILURE, "auto_ready": False}
    assert _run(_post(env)) == {"code": 102, "message": READ_FAILURE}


def test_p_sf2_a_cancelled_read_neither_blocks_the_loop_nor_cancels_the_flight(env):
    env.store.rows["kb-1"] = _kb(parser_config={"symbol_domain": "tcm"})
    env.store.gate = threading.Event()

    async def _scenario():
        req = asyncio.ensure_future(_get(env))
        while not env.store.gate_entered.is_set():
            await asyncio.sleep(0.01)
        flight = env.cov._AUTO_FLIGHTS[("t-1", "kb-1")]
        threading.Timer(2.0, env.store.gate.set).start()  # released from another thread
        t0 = time.monotonic()
        req.cancel()
        with pytest.raises(asyncio.CancelledError):
            await req
        elapsed = time.monotonic() - t0
        assert not flight.cancelled()
        result = await asyncio.wait_for(asyncio.shield(flight), 10)
        return elapsed, result

    elapsed, result = _run(asyncio.wait_for(_scenario(), 20))
    assert elapsed < 0.5
    assert result[0] == "ok"


def test_p_sf3_a_joined_flight_never_carries_an_access_decision(env):
    env.store.rows["kb-1"] = _kb(tenant_id="owner", permission=TenantPermission.TEAM.value, parser_config={"symbol_domain": "tcm"})
    env.store.joined["t-1"] = ["owner"]
    env.store.gate = threading.Event()

    async def _scenario():
        first = asyncio.ensure_future(_get(env))
        while not env.store.gate_entered.is_set():
            await asyncio.sleep(0.01)
        env.store.joined["t-1"] = []  # removed from the team while the flight is open
        second = await _get(env)
        env.store.gate.set()
        return await first, second

    first, second = _run(asyncio.wait_for(_scenario(), 20))
    assert first["data"] == {"status": "none", "symbol_map": "tcm"}
    assert second == {"code": 102, "message": "You don't own the dataset kb-1."}


def test_p_sf4_reads_of_distinct_keys_use_at_most_the_slot_count(env):
    for i in range(6):
        env.store.rows[f"kb-{i}"] = _kb(f"kb-{i}", parser_config={"symbol_domain": "tcm"})
    env.store.gate = threading.Event()

    async def _scenario():
        reqs = [asyncio.ensure_future(_get(env, dataset_id=f"kb-{i}")) for i in range(6)]
        while not env.store.gate_entered.is_set():
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.3)
        held = env.store.active
        env.store.gate.set()
        out = await asyncio.gather(*reqs)
        return held, out

    held, out = _run(asyncio.wait_for(_scenario(), 20))
    assert held == env.cov.COVERAGE_READ_SLOTS == 4
    assert env.store.max_active == 4
    assert all(o["data"]["symbol_map"] == "tcm" for o in out)


def test_p_sf6_raising_reads_release_their_slots(env):
    env.store.access_error = RuntimeError("db gone")

    async def _scenario():
        outs = await asyncio.gather(*[_get(env, dataset_id=f"kb-{i}") for i in range(6)])
        env.store.access_error = None
        env.store.rows["kb-ok"] = _kb("kb-ok", parser_config={"symbol_domain": "tcm"})
        healthy = await _get(env, dataset_id="kb-ok")
        return outs, healthy

    outs, healthy = _run(asyncio.wait_for(_scenario(), 10))
    assert all(o["code"] == 100 for o in outs)
    assert healthy["data"] == {"status": "none", "symbol_map": "tcm"}


class _ExplodingRow:
    """A row whose parser_config raises: an unexpected (programming) error in
    U1 propagates instead of being classified."""

    id, tenant_id, status, permission = "kb-1", "t-1", StatusEnum.VALID.value, TenantPermission.ME.value

    @property
    def parser_config(self):
        raise RuntimeError("unexpected")


def test_p_sf5_an_unawaited_failure_is_retrieved_and_never_evicts_a_newer_flight(env):
    env.store.rows["kb-1"] = _ExplodingRow()
    env.store.gate = threading.Event()
    unretrieved = []

    async def _scenario():
        loop = asyncio.get_running_loop()
        loop.set_exception_handler(lambda _l, ctx: unretrieved.append(ctx))
        req = asyncio.ensure_future(_get(env))
        while not env.store.gate_entered.is_set():
            await asyncio.sleep(0.01)
        old = env.cov._AUTO_FLIGHTS[("t-1", "kb-1")]
        req.cancel()
        with pytest.raises(asyncio.CancelledError):
            await req
        # A newer flight takes the key before the old one lands.
        newer = loop.create_future()
        env.cov._AUTO_FLIGHTS[("t-1", "kb-1")] = newer

        def _raise_in_worker(_dataset_id, _maps):
            raise RuntimeError("unexpected")

        env.store.gate.set()
        while not old.done():
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.05)
        # The flight raised with no awaiter (read without retrieving it).
        assert not old.cancelled() and isinstance(old._exception, RuntimeError)
        del old
        assert env.cov._AUTO_FLIGHTS.get(("t-1", "kb-1")) is newer
        newer.cancel()
        # A detached read that raises with no awaiter is retrieved by its callback.
        task = env.cov._spawn_read(_raise_in_worker, "kb-1", {})
        while not task.done():
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.05)
        del task
        # A detached read that is cancelled logs no callback error.
        gate2 = threading.Event()
        cancelled = env.cov._spawn_read(lambda: gate2.wait(5))
        await asyncio.sleep(0.05)
        cancelled.cancel()
        gate2.set()
        await asyncio.sleep(0.2)

    import gc

    _run(asyncio.wait_for(_scenario(), 20))
    gc.collect()
    assert not [c for c in unretrieved if "never retrieved" in str(c.get("message", ""))]
    assert not [c for c in unretrieved if "exception in callback" in str(c.get("message", "")).lower()]
    assert env.cov._COVERAGE_READS == set()


# ---------------------------------------------------------------- parity


@pytest.fixture
def real_vp(monkeypatch):
    vp = _REAL_VP
    monkeypatch.setattr(vp, "get_symbol_lexicon", lambda: SimpleNamespace(known_domains=set(KNOWN), listing_errors=[]))
    return vp


HEALTHY_U1 = {
    "configured": ({"symbol_domain": "tcm"}, {}),
    "configured_list": ({"symbol_domain": ["Music ", "junk"]}, {}),
    "meta_only": ({}, {"domain": {"music": ["d"]}}),
    "junk": ({"symbol_domain": "junk"}, {"domain": {"junk2": ["d"]}}),
    "none": ({}, {}),
    "configured_junk_meta_ok": ({"symbol_domain": 7}, {"domain": {"tcm": ["d"]}}),
    "two": ({"symbol_domain": ["tcm", "music"]}, {}),
    "unmapped_known": ({"symbol_domain": "astro"}, {}),
}


@pytest.mark.parametrize("cell", sorted(HEALTHY_U1))
def test_p_u1h_u1_matches_the_chat_resolver_on_healthy_reads(env, real_vp, monkeypatch, cell):
    parser_config, metas = HEALTHY_U1[cell]
    row = _kb(parser_config=parser_config)
    env.store.rows["kb-1"] = row
    env.store.metas["kb-1"] = metas
    monkeypatch.setitem(sys.modules, "api.db.services.vision_pipeline", real_vp)
    monkeypatch.setattr(real_vp.KnowledgebaseService, "get_by_id", classmethod(lambda cls, _id: (True, row)))
    monkeypatch.setattr(real_vp.DocMetadataService, "get_flatted_meta_by_kbs", classmethod(lambda cls, _ids: metas))
    expected = env.cov.select_symbol_map(real_vp._detect_symbol_domains(["kb-1"]), dict(MAPS))
    kind, value, _row, _path = env.cov._resolve_auto("kb-1")
    assert (value if kind == "ok" else None, "" if kind == "ok" else value) == expected
    assert kind in {"ok", "refused"}


def test_p_u1h_lifted_helper_is_the_resolvers_reader(real_vp):
    assert real_vp.known_symbol_domains(["TCM ", "junk", 3]) == {"tcm"}
    assert real_vp.known_symbol_domains("music") == {"music"}
    assert real_vp.known_symbol_domains(None) == set()
    assert real_vp.known_symbol_domains({"astro": 1}) == set()  # a dict is not a value list


HEALTHY_U3 = {
    "owner": dict(tenant_id="t-1"),
    "missing": None,
    "invalid_status": dict(tenant_id="t-1", status=StatusEnum.INVALID.value),
    "private_non_owner": dict(tenant_id="owner"),
    "team_joined": dict(tenant_id="owner", permission=TenantPermission.TEAM.value, joined=["owner"]),
    "team_not_joined": dict(tenant_id="owner", permission=TenantPermission.TEAM.value, joined=["other"]),
}


@pytest.mark.parametrize("cell", sorted(HEALTHY_U3))
def test_p_u3_access_matches_accessible_on_healthy_reads(env, monkeypatch, cell):
    from api.db.services import knowledgebase_service as kbs

    spec = HEALTHY_U3[cell]
    joined = []
    if spec is not None:
        spec = dict(spec)
        joined = spec.pop("joined", [])
        env.store.rows["kb-1"] = _kb(**spec)
    env.store.joined["t-1"] = joined
    row = env.store.rows.get("kb-1")
    monkeypatch.setattr(kbs.KnowledgebaseService, "get_by_id", classmethod(lambda cls, _id: (row is not None, row)))
    monkeypatch.setattr(kbs.TenantService, "get_joined_tenants_by_user_id", lambda _u: [{"tenant_id": t} for t in joined])
    accessible = kbs.KnowledgebaseService.accessible.__func__.__wrapped__(kbs.KnowledgebaseService, "kb-1", "t-1")
    assert env.cov._coverage_access("kb-1", "t-1") is accessible


# ---------------------------------------------------------------- U2


def test_p_u2_zero_candidate_text_is_exact():
    from rag.utils.corpus_coverage import select_symbol_map

    assert select_symbol_map(None, dict(MAPS)) == (None, ZERO_REASON)


# ---------------------------------------------------------------- R-10 (residual of invariant 254)


def _real_listing(env, monkeypatch, directory):
    """The route's real ``_available_symbol_maps`` (the env fixture replaces it), reading only ``directory``."""
    spec = importlib.util.spec_from_file_location("coverage_api_r10", SOURCE)
    fresh = importlib.util.module_from_spec(spec)
    fresh.manager = _PassthroughManager()
    spec.loader.exec_module(fresh)
    monkeypatch.setattr(fresh, "_symbol_map_dirs", lambda: [directory])
    monkeypatch.setattr(env.cov, "_available_symbol_maps", fresh._available_symbol_maps)
    return fresh._available_symbol_maps


def _unreadable(monkeypatch, directory):
    real = os.scandir

    def _scandir(path="."):
        if Path(path) == directory:
            raise PermissionError(13, "Permission denied", str(path))
        return real(path)

    monkeypatch.setattr(os, "scandir", _scandir)


def test_r10_unreadable_map_directory_is_a_failed_read_not_the_zero_advice(env, monkeypatch, tmp_path):
    env.store.rows["kb-1"] = _kb(parser_config={"symbol_domain": "tcm"})
    (tmp_path / "tcm.json").write_text("{}")
    listing = _real_listing(env, monkeypatch, tmp_path)
    assert listing() == {"tcm": tmp_path / "tcm.json"}
    assert _run(_get(env))["data"] == {"status": "none", "symbol_map": "tcm"}

    _unreadable(monkeypatch, tmp_path)
    with pytest.raises(PermissionError):
        listing()
    assert _run(_get(env))["data"] == {"status": "none", "auto_error": READ_FAILURE, "auto_ready": False}
    assert _run(_post(env)) == {"code": 102, "message": READ_FAILURE}
    assert _run(_post(env, "tcm"))["code"] == 100


def test_r10_configured_symlink_loop_is_a_failed_read(env, monkeypatch, tmp_path):
    """Sol code r1: ``Path.is_dir`` is False for a symlink loop, which dropped the configured directory as absent."""
    env.store.rows["kb-1"] = _kb(parser_config={"symbol_domain": "tcm"})
    spec = importlib.util.spec_from_file_location("coverage_api_r10_dirs", SOURCE)
    fresh = importlib.util.module_from_spec(spec)
    fresh.manager = _PassthroughManager()
    spec.loader.exec_module(fresh)
    monkeypatch.setattr(fresh, "get_project_base_directory", lambda: str(tmp_path / "repo"))
    loop = tmp_path / "loop"
    loop.symlink_to(loop)
    monkeypatch.setenv("RAGFLOW_SYMBOL_MAP_PATHS", str(loop))
    assert loop in fresh._symbol_map_dirs()
    monkeypatch.setattr(env.cov, "_available_symbol_maps", fresh._available_symbol_maps)
    assert _run(_get(env))["data"] == {"status": "none", "auto_error": READ_FAILURE, "auto_ready": False}

    # A configured map file (not a directory) is skipped by this route, as before.
    (tmp_path / "one.json").write_text("{}")
    monkeypatch.setenv("RAGFLOW_SYMBOL_MAP_PATHS", str(tmp_path / "one.json"))
    assert "one" not in fresh._available_symbol_maps()

    # Sol code r2: a configured directory that is gone, or a path under a file, is a failed listing (only the
    # built-in locations may be absent).
    for broken in (tmp_path / "gone", tmp_path / "one.json" / "maps"):
        monkeypatch.setenv("RAGFLOW_SYMBOL_MAP_PATHS", str(broken))
        with pytest.raises(OSError):
            fresh._available_symbol_maps()
        assert _run(_get(env))["data"] == {"status": "none", "auto_error": READ_FAILURE, "auto_ready": False}


def test_r10_missing_map_directory_has_no_maps(env, monkeypatch, tmp_path):
    env.store.rows["kb-1"] = _kb(parser_config={"symbol_domain": "tcm"})
    _real_listing(env, monkeypatch, tmp_path / "absent")
    assert _run(_get(env))["data"] == {"status": "none", "auto_error": env.cov.select_symbol_map(None, {})[1]}


def test_r10_lexicon_listing_failure_is_a_failed_read_not_the_zero_advice(env, monkeypatch):
    """The domain lookup's own map listing (symbol_lexicon) failed: its domains are unknown, not absent."""
    env.store.rows["kb-1"] = _kb(parser_config={"symbol_domain": "tcm"})
    vp = sys.modules["api.db.services.vision_pipeline"]
    broken = SimpleNamespace(known_domains=set(), listing_errors=["/maps: [Errno 13] Permission denied"])
    monkeypatch.setattr(vp, "get_symbol_lexicon", lambda: broken)
    assert _run(_get(env))["data"] == {"status": "none", "auto_error": READ_FAILURE, "auto_ready": False}
    assert _run(_post(env)) == {"code": 102, "message": READ_FAILURE}


def test_r10_both_domain_lookups_read_the_checked_lexicon(env, monkeypatch):
    env.store.rows["kb-1"] = _kb(parser_config={})
    env.store.metas["kb-1"] = {"domain": {"music": ["d"]}}
    vp = sys.modules["api.db.services.vision_pipeline"]
    checked = SimpleNamespace(known_domains=set(KNOWN), listing_errors=[])
    seen = []

    def _known(values, lexicon=None):
        seen.append(lexicon)
        return _known_symbol_domains(values)

    monkeypatch.setattr(vp, "get_symbol_lexicon", lambda: checked)
    monkeypatch.setattr(vp, "known_symbol_domains", _known)
    assert _run(_get(env))["data"] == {"status": "none", "symbol_map": "music"}
    assert seen == [checked, checked]
