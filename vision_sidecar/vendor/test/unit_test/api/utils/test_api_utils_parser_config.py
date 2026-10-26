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

import sys
import types
import warnings

warnings.filterwarnings(
    "ignore",
    message="pkg_resources is deprecated as an API.*",
    category=UserWarning,
)


def _install_cv2_stub_if_unavailable():
    try:
        import cv2  # noqa: F401
        return
    except Exception:
        pass

    stub = types.ModuleType("cv2")
    stub.__getattr__ = lambda _name: 0
    sys.modules["cv2"] = stub


def _stub_heavy_deps_if_broken():
    try:
        from pyobvector import ARRAY  # noqa: F401
        return
    except Exception:
        pass

    stub_modules = [
        "rag.utils.ob_conn",
        "rag.utils.es_conn",
        "rag.utils.infinity_conn",
        "common.doc_store",
        "common.doc_store.es_conn_base",
        "common.doc_store.infinity_conn_base",
        "common.doc_store.ob_conn_base",
        "common.settings",
    ]
    for mod_name in stub_modules:
        if mod_name in sys.modules:
            continue
        stub = types.ModuleType(mod_name)
        if mod_name == "common.settings":
            stub.REDIS = {"db": 0}
            stub.DATABASE = {
                "name": "ragflow_test",
                "host": "127.0.0.1",
                "port": 3306,
                "user": "root",
                "password": "",
            }
            stub.DATABASE_TYPE = "mysql"
            stub.DOC_ENGINE = "elasticsearch"
            stub.SVR_QUEUE_NAME = "rag_flow_svr_queue"
            stub.SECRET_KEY = "test"
            stub.TOKEN_EXPIRE_IN = 3600
            stub.CLIENT_AUTHENTICATION = False
            stub.HTTP_APP_KEY = ""
        sys.modules[mod_name] = stub


def _stub_missing_modules():
    def _stub_attr(attr):
        # Dunders must stay absent: torch's import reads `__file__` of every loaded module, and a
        # stub answering it with a class made `import torch` fail, so torch itself got stubbed.
        if attr.startswith("__"):
            raise AttributeError(attr)
        return type(attr, (), {"__init__": lambda self, *args, **kwargs: None})

    def _make_pkg_stub(name):
        stub = types.ModuleType(name)
        stub.__path__ = []
        stub.__getattr__ = _stub_attr
        return stub

    for prefix in ["colpali_engine", "peft", "torch", "torchvision", "transformers"]:
        try:
            __import__(prefix)
            continue
        except Exception:
            pass
        for mod_name in [
            prefix,
            f"{prefix}.models",
            f"{prefix}.utils",
            f"{prefix}.config",
            f"{prefix}.nn",
            f"{prefix}.nn.functional",
            f"{prefix}.cuda",
            f"{prefix}.transforms",
            f"{prefix}.auto",
        ]:
            if mod_name not in sys.modules:
                sys.modules[mod_name] = _make_pkg_stub(mod_name)
    torch_stub = sys.modules.get("torch")
    if isinstance(torch_stub, types.ModuleType) and not torch_stub.__dict__.get("__file__"):
        def identity_context(*args, **kwargs):
            return lambda fn: fn

        torch_stub.inference_mode = identity_context
        torch_stub.no_grad = identity_context


_install_cv2_stub_if_unavailable()
_stub_heavy_deps_if_broken()
_stub_missing_modules()

from pydantic import ValidationError

from api.utils.api_utils import get_parser_config
from api.utils.validation_utils import ParserConfig, RaptorConfig
from common import settings


def test_get_parser_config_does_not_hardcode_env_vision_model(monkeypatch):
    monkeypatch.setattr(
        settings,
        "VISION_RETRIEVAL_MDL",
        "vidore/colqwen2.5-v0.2@HuggingFace",
        raising=False,
    )

    parser_config = get_parser_config("naive", None)

    assert parser_config["vision_retrieval_id"] is None
    assert parser_config["tenant_vision_retrieval_id"] is None


def test_parser_config_accepts_tenant_vision_model_id_without_name():
    parser_config = ParserConfig(
        enable_vision_rag=True,
        tenant_vision_retrieval_id=22,
    )

    assert parser_config.enable_vision_rag is True
    assert parser_config.tenant_vision_retrieval_id == 22
    assert parser_config.vision_retrieval_id is None


def test_parser_config_accepts_provider_instance_uuid_for_vision_model():
    model_id = "1234567890abcdef1234567890abcdef"
    parser_config = ParserConfig(
        enable_vision_rag=True,
        vision_retrieval_id=model_id,
        tenant_vision_retrieval_id=model_id,
    )

    assert parser_config.tenant_vision_retrieval_id == model_id


def test_a_dataset_create_requires_some_vision_model_when_vision_rag_enabled():
    # Fork (F-SET-3, invariant 182): the check lives on the create request, where the config
    # is complete. A partial ParserConfig (an update) may rely on the stored model.
    from api.utils.validation_utils import CreateDatasetReq

    ParserConfig(enable_vision_rag=True)
    try:
        CreateDatasetReq(name="x", parser_config={"enable_vision_rag": True})
    except ValidationError as exc:
        assert "vision_retrieval_id or tenant_vision_retrieval_id" in str(exc)
    else:
        raise AssertionError("Expected CreateDatasetReq validation to fail without a vision model")


def test_parser_config_accepts_chunk_token_num_zero_for_grouping():
    # 0 is the fused-children / element-grouping mode the artifact-enrichment GROUP layer requires
    # (enrichment_ungrouped_by_config). The dataset "Element grouping" toggle sets it; the API must
    # accept it. Guards the ge=0 change against a rebase restoring ge=1 (invariant 147).
    assert ParserConfig(chunk_token_num=0).chunk_token_num == 0
    # a normal size is still fine; a negative value is still rejected
    assert ParserConfig(chunk_token_num=512).chunk_token_num == 512
    try:
        ParserConfig(chunk_token_num=-1)
    except ValidationError:
        pass
    else:
        raise AssertionError("Expected ParserConfig to reject a negative chunk_token_num")


def test_raptor_config_preserves_fork_scope_and_algorithm_controls():
    config = RaptorConfig.model_validate(
        {
            "use_raptor": True,
            "threshold": 0.42,
            "scope": "dataset",
            "clustering_method": "ahc",
            "tree_builder": "psi",
        }
    )

    assert config.clustering_threshold == 0.42
    assert config.scope == "dataset"
    assert config.clustering_method == "ahc"
    assert config.tree_builder == "psi"


def test_raptor_config_preserves_unrelated_extension_controls():
    config = RaptorConfig.model_validate(
        {
            "use_raptor": True,
            "ext": {
                "tree_builder": "psi",
                "psi_bucket_size": 777,
                "psi_exact_max_leaves": 1234,
            },
        }
    )

    assert config.tree_builder == "psi"
    assert config.ext == {
        "psi_bucket_size": 777,
        "psi_exact_max_leaves": 1234,
    }


def test_raptor_canonical_controls_win_over_conflicting_legacy_extensions():
    config = RaptorConfig.model_validate(
        {
            "use_raptor": True,
            "scope": "file",
            "clustering_method": "gmm",
            "tree_builder": "raptor",
            "ext": {
                "scope": "dataset",
                "clustering_method": "ahc",
                "tree_builder": "psi",
                "psi_bucket_size": 777,
            },
        }
    )

    assert config.scope == "file"
    assert config.clustering_method == "gmm"
    assert config.tree_builder == "raptor"
    assert config.ext == {"psi_bucket_size": 777}


def test_raptor_legacy_extension_scope_is_lifted_and_removed():
    config = RaptorConfig.model_validate({"use_raptor": True, "ext": {"scope": "dataset"}})

    assert config.scope == "dataset"
    assert config.ext == {}
