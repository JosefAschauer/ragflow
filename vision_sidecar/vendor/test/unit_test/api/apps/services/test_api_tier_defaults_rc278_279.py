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
"""RC-278 / RC-279 (fork): the API-tier parser_config default cells (SDK, HTTP and restful tiers) expect what the
fork's server stores.

The API tier cannot run here (its conftest writes to the live server), so each tier's real test cells are loaded by
path and run against an in-process server: the real ``dataset_api_service.create_dataset`` / ``update_dataset``,
``KnowledgebaseService.create_with_name`` and ``get_parser_config``, with only the row store, the tenant read and the
name dedupe stubbed (no database connection is allowed). The SDK cells drive the real SDK client
(``sdk/python/ragflow_sdk``). Records: docs/develop/audits/prodbug_round4_20261025/rc278_*.md, rc279_*.md."""

import asyncio
import importlib
import importlib.util
import inspect
import os
import sys
import types
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parents[5]
# Overridable so a mutant copy of the API-tier files can be run against the same server.
TESTCASES = Path(os.environ.get("RC279_TESTCASES") or REPO / "test" / "testcases")
SPARSE_MODE, SPARSE_MODEL, TENANT_LLM = "bm25", "rc279-sparse-model", "rc279-chat@Tenant"


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _sdk_package(monkeypatch):
    for pkg, path in (("ragflow_sdk", REPO / "sdk/python/ragflow_sdk"), ("ragflow_sdk.modules", REPO / "sdk/python/ragflow_sdk/modules")):
        module = types.ModuleType(pkg)
        module.__path__ = [str(path)]
        monkeypatch.setitem(sys.modules, pkg, module)
    dataset = importlib.import_module("ragflow_sdk.modules.dataset")
    client = _load(REPO / "sdk/python/ragflow_sdk/ragflow.py", "ragflow_sdk.ragflow")
    sys.modules["ragflow_sdk"].DataSet = dataset.DataSet
    sys.modules["ragflow_sdk"].RAGFlow = client.RAGFlow
    return dataset.DataSet, client.RAGFlow


@pytest.fixture
def configs(monkeypatch):
    # configs.py calls pytest.exit at import without these, which would end this whole session.
    for name in ("ZHIPU_AI_API_KEY", "SILICONFLOW_API_KEY"):
        monkeypatch.setenv(name, "unit-test")
    monkeypatch.setenv("API_PROXY_SCHEME", "python")
    module = _load(TESTCASES / "configs.py", "_rc279_api_test_configs")
    monkeypatch.setitem(sys.modules, "configs", module)
    monkeypatch.setitem(sys.modules, "test.testcases.configs", module)
    return module


class _Response:
    def __init__(self, body, status_code=200):
        self._body, self.status_code = body, status_code

    def json(self):
        return deepcopy(self._body)


class _Server:
    """The Python server's create/update/list for datasets, in process, over a dict row store."""

    def __init__(self, monkeypatch):
        from api.apps.services import dataset_api_service as svc
        from api.db import db_models
        from api.db.services import knowledgebase_service as kbs
        from api.db.services.knowledgebase_service import KnowledgebaseService as KB
        from api.db.services.user_service import TenantService
        from api.utils.validation_utils import CreateDatasetReq, UpdateDatasetReq

        def _refuse(*_a, **_k):
            raise AssertionError("test reached the configured database server")

        monkeypatch.setattr(db_models.DB, "connect", _refuse)
        # Two environment values no default carries, so a carried value is told apart from a hard-coded one.
        monkeypatch.setenv("VISION_SPARSE_MODE", SPARSE_MODE)
        monkeypatch.setenv("VISION_SPARSE_MODEL", SPARSE_MODEL)
        self.svc, self.create_req, self.update_req = svc, CreateDatasetReq, UpdateDatasetReq
        self.rows: dict[str, dict] = {}
        tenant = SimpleNamespace(id="t-1", llm_id=TENANT_LLM, embd_id="embd@Tenant")
        monkeypatch.setattr(kbs, "duplicate_name", lambda _query, name, **_k: name)
        monkeypatch.setattr(TenantService, "get_by_id", classmethod(lambda cls, _id: (True, tenant)))
        create_with_name = inspect.getattr_static(KB, "create_with_name").__func__
        monkeypatch.setattr(KB, "create_with_name", classmethod(inspect.unwrap(create_with_name)))
        monkeypatch.setattr(KB, "save_with_unique_name", classmethod(lambda cls, row, _name=None: (self._save(row), row["name"])))
        monkeypatch.setattr(KB, "dataset_name_taken", classmethod(lambda cls, *_a, **_k: False))
        monkeypatch.setattr(KB, "get_by_id", classmethod(lambda cls, kb_id: (kb_id in self.rows, self._model(kb_id))))
        monkeypatch.setattr(KB, "get_kb_by_id", classmethod(lambda cls, kb_id, _tenant: [self._model(kb_id)] if kb_id in self.rows else []))
        monkeypatch.setattr(KB, "get_or_none", classmethod(lambda cls, **k: self._model(k["id"]) if k.get("id") in self.rows else None))
        monkeypatch.setattr(KB, "update_by_id", classmethod(lambda cls, kb_id, data: self.rows[kb_id].update(deepcopy(data)) or 1))
        # RC-267: the update without a name goes through the row-locked save (a transaction on the configured database).
        # Same contract in process: prepare runs on the stored row, a refusal writes nothing, the write is update_by_id.
        monkeypatch.setattr(KB, "update_dataset_locked", classmethod(lambda cls, kb_id, data, prepare: self._locked_save(kb_id, data, prepare)))
        # Side effects after the stored row is written (documents, connectors): not part of the parser_config.
        monkeypatch.setattr(svc, "_propagate_vision_settings_to_unparsed_documents", lambda *_a, **_k: None)
        monkeypatch.setattr(svc.Connector2KbService, "link_connectors", classmethod(lambda cls, *_a: []))
        # RC-357: the converge step after a committed save is not part of the parser_config either. Importing the route
        # module initialises the configured doc store (a real Qdrant connection), so C would otherwise run against it.
        from api.db.services import vision_quantization_converge

        def _converged(_dataset_id):
            from concurrent.futures import Future

            future = Future()
            future.set_result(vision_quantization_converge.ConvergeOutcome("CONVERGED", None, None, "stub"))
            return future

        monkeypatch.setattr(vision_quantization_converge, "submit_vision_converge", _converged)

    def _locked_save(self, kb_id, data, prepare):
        if kb_id not in self.rows:
            return 0, None, None
        row = self._model(kb_id)
        row.vision_generation = getattr(row, "vision_generation", 0)
        data, refusal, _bump_from = prepare(row, dict(data))
        if refusal:
            return 0, refusal, row
        return self.rows[kb_id].update(deepcopy(data)) or 1, None, row

    def _save(self, row):
        self.rows[row["id"]] = {"pipeline_id": "", "chunk_num": 0, "pagerank": 0, "doc_num": 0, **deepcopy(row)}
        return True

    def _model(self, kb_id):
        if kb_id not in self.rows:
            return None
        row = self.rows[kb_id]
        return SimpleNamespace(**deepcopy(row), to_dict=lambda: deepcopy(row))

    def create(self, payload):
        try:
            req = self.create_req(**deepcopy(payload)).model_dump(by_alias=True, exclude_unset=False)
        except Exception as exc:
            return {"code": 101, "message": str(exc)}
        # The route (api/apps/restful_apis/dataset_api.py, F-SET-15): only the parser_config keys the client sent.
        sent = self.create_req(**deepcopy(payload)).model_dump(by_alias=True, exclude_unset=True)
        if req.get("parser_config") is not None:
            req["parser_config"] = sent.get("parser_config")
        ok, data = asyncio.run(self.svc.create_dataset("t-1", req))
        return {"code": 0, "data": data} if ok else {"code": 102, "message": data}

    def update(self, kb_id, payload):
        req = self.update_req(**deepcopy(payload), dataset_id=kb_id).model_dump(by_alias=True, exclude_unset=True)
        req.pop("dataset_id", None)
        ok, data = asyncio.run(self.svc.update_dataset("t-1", kb_id, req))
        return {"code": 0, "data": data} if ok else {"code": 102, "message": data}

    def list(self, params=None):
        params = params or {}
        rows = [r for r in reversed(list(self.rows.values())) if params.get("id") in (None, r["id"]) and params.get("name") in (None, r["name"])]
        return {"code": 0, "data": [self.svc.remap_dictionary_keys(deepcopy(r)) for r in rows]}


@pytest.fixture
def server(monkeypatch):
    return _Server(monkeypatch)


def _test_module(monkeypatch, relative, name, **stubs):
    """Load one API-tier test module by path with its harness imports stubbed (``common`` only while loading:
    the name is also the server's package)."""
    fakes = {
        "utils": SimpleNamespace(encode_avatar=lambda *_a: ""),
        "utils.file_utils": SimpleNamespace(create_image_file=lambda *_a: None, create_txt_file=lambda *_a: None),
        "utils.hypothesis_utils": SimpleNamespace(valid_names=lambda: None),
        "utils.engine_utils": SimpleNamespace(get_doc_engine=lambda *_a: "elasticsearch"),
        "libs": SimpleNamespace(),
        "libs.auth": SimpleNamespace(RAGFlowHttpApiAuth=lambda *_a, **_k: None),
        **stubs,
    }
    loading_only = {key: fakes.pop(key) for key in ("common",) if key in fakes}
    for key, value in fakes.items():
        monkeypatch.setitem(sys.modules, key, value)
    saved = {key: sys.modules.get(key) for key in loading_only}
    sys.modules.update(loading_only)
    try:
        return _load(TESTCASES / relative, name)
    finally:
        for key, value in saved.items():
            if value is None:
                sys.modules.pop(key, None)
            else:
                sys.modules[key] = value


# ── the expectation table equals the server helper ──────────────────────────────────────────────────────


def test_naive_defaults_table_matches_the_server(configs, monkeypatch):
    monkeypatch.setenv("VISION_SPARSE_MODE", SPARSE_MODE)
    monkeypatch.setenv("VISION_SPARSE_MODEL", SPARSE_MODEL)
    from api.utils.api_utils import get_parser_config

    stored = {**get_parser_config("naive", None), "llm_id": TENANT_LLM}
    assert configs.expected_default_parser_config(stored) == stored
    # The environment-driven keys and llm_id come from the dataset, not from the table.
    other = {**stored, "vision_sparse_mode": "off", "vision_sparse_model_id": None, "llm_id": "x@y"}
    assert configs.expected_default_parser_config(other) == other


# ── SDK tier (RC-278 switch cells, RC-279 default cells), real SDK client ─────────────────────────────────


@pytest.fixture
def sdk(configs, server, monkeypatch):
    DataSet, RAGFlow = _sdk_package(monkeypatch)

    class _Client(RAGFlow):
        def post(self, path, json=None, stream=False, files=None):
            assert path == "/datasets"
            return _Response(server.create(json))

        def get(self, path, params=None, json=None):
            return _Response(server.list({k: v for k, v in (params or {}).items() if k in ("id", "name") and v}))

        def put(self, path, json):
            return _Response(server.update(path.rsplit("/", 1)[1], json))

    client = _Client("key", "http://in-process")
    update = _test_module(monkeypatch, "test_sdk_api/test_dataset_mangement/test_update_dataset.py", "_rc278_sdk_update")
    create = _test_module(monkeypatch, "test_sdk_api/test_dataset_mangement/test_create_dataset.py", "_rc279_sdk_create")
    return SimpleNamespace(client=client, update=update, create=create, DataSet=DataSet)


SDK_UPDATE_CELLS = [
    "test_parser_config_empty",
    "test_parser_config_none",
    "test_parser_config_empty_with_chunk_method_change",
    "test_parser_config_unset_with_chunk_method_change",
    "test_parser_config_none_with_chunk_method_change",
]
CREATE_CELLS = ["test_parser_config_empty", "test_parser_config_unset", "test_parser_config_none"]


@pytest.mark.parametrize("cell", SDK_UPDATE_CELLS)
def test_sdk_update_cells_pass_against_the_server(sdk, server, cell):
    dataset = sdk.client.create_dataset(name="dataset_1")
    getattr(sdk.update.TestDatasetUpdate(), cell)(sdk.client, dataset)
    stored = next(iter(server.rows.values()))["parser_config"]
    assert stored["vision_sparse_mode"] == SPARSE_MODE and stored["vision_sparse_model_id"] == SPARSE_MODEL


@pytest.mark.parametrize("cell", CREATE_CELLS)
def test_sdk_create_cells_pass_against_the_server(sdk, server, cell):
    getattr(sdk.create.TestDatasetCreate(), cell)(sdk.client)
    stored = next(iter(server.rows.values()))["parser_config"]
    assert stored["llm_id"] == TENANT_LLM


def test_sdk_empty_parser_config_object_sends_and_stores_the_client_defaults(sdk, server):
    """The SDK-empty create cell's expectation: what the SDK sends is kept over the defaults."""
    sent = sdk.DataSet.ParserConfig(sdk.client, {}).to_json()
    sdk.client.create_dataset(name="x", parser_config=sdk.DataSet.ParserConfig(sdk.client, {}))
    stored = next(iter(server.rows.values()))["parser_config"]
    assert sent and all(stored[k] == v for k, v in sent.items())
    assert stored["vision_sparse_mode"] == sent["vision_sparse_mode"] != SPARSE_MODE


# ── HTTP tier (RC-279 default cells; the switch cells are RC-248's) ───────────────────────────────────────


@pytest.fixture
def http(configs, server, monkeypatch):
    common = SimpleNamespace(
        list_datasets=lambda _auth, params=None: server.list(params),
        update_dataset=lambda _auth, kb_id, payload: server.update(kb_id, payload),
        create_dataset=lambda _auth, payload: server.create(payload),
    )
    common.delete_all_datasets = lambda *_a, **_k: None
    stubs = {"common": common, "test_http_api": SimpleNamespace(common=common), "test_http_api.common": common}
    update = _test_module(monkeypatch, "test_http_api/test_dataset_management/test_update_dataset.py", "_rc279_http_update", **stubs)
    create = _test_module(monkeypatch, "test_http_api/test_dataset_management/test_create_dataset.py", "_rc279_http_create", **stubs)
    return SimpleNamespace(update=update, create=create, add=lambda: server.create({"name": "dataset_1"})["data"]["id"])


@pytest.mark.parametrize("cell", SDK_UPDATE_CELLS)
def test_http_update_cells_pass_against_the_server(http, cell):
    getattr(http.update.TestDatasetUpdate(), cell)(None, http.add())


@pytest.mark.parametrize("cell", CREATE_CELLS)
def test_http_create_cells_pass_against_the_server(http, cell):
    getattr(http.create.TestDatasetCreate(), cell)(None)


# ── restful tier (RC-279) ─────────────────────────────────────────────────────────────────────────────────


def test_restful_update_defaults_cell_passes_against_the_server(configs, server, monkeypatch):
    module = _test_module(monkeypatch, "restful_api/test_datasets.py", "_rc279_restful")

    class _Rest:
        def post(self, path, json=None):
            return _Response(server.create(json))

        def put(self, path, json=None):
            return _Response(server.update(path.rsplit("/", 1)[1], json))

        def get(self, path, params=None):
            return _Response(server.list(params))

    module.test_dataset_update_parser_config_defaults_contract(_Rest(), None)
