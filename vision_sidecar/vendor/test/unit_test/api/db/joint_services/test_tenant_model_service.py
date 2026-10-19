import importlib.util
import json
import sys
import types
from pathlib import Path
from types import SimpleNamespace


def _load_tenant_model_service(monkeypatch):
    path = Path(__file__).resolve().parents[5] / "api/db/joint_services/tenant_model_service.py"

    api_pkg = types.ModuleType("api")
    api_pkg.__path__ = []
    api_db_pkg = types.ModuleType("api.db")
    api_db_pkg.__path__ = []
    api_db_services_pkg = types.ModuleType("api.db.services")
    api_db_services_pkg.__path__ = []
    api_db_joint_pkg = types.ModuleType("api.db.joint_services")
    api_db_joint_pkg.__path__ = []
    api_utils_pkg = types.ModuleType("api.utils")
    api_utils_pkg.__path__ = []
    common_pkg = types.ModuleType("common")
    common_pkg.__path__ = []

    fake_settings = types.ModuleType("common.settings")

    # get_uuid is imported at module top for the default-model seeding helpers.
    fake_misc_utils = types.ModuleType("common.misc_utils")
    _uuid_counter = iter(range(1, 10_000_000))
    fake_misc_utils.get_uuid = lambda: f"uuid-{next(_uuid_counter)}"

    fake_constants = types.ModuleType("common.constants")
    fake_constants.LLMType = SimpleNamespace(
        CHAT=SimpleNamespace(value="chat"),
        IMAGE2TEXT=SimpleNamespace(value="image2text"),
        EMBEDDING=SimpleNamespace(value="embedding"),
        VISION_RETRIEVAL=SimpleNamespace(value="vision_retrieval"),
        SPEECH2TEXT=SimpleNamespace(value="speech2text"),
        ASR=SimpleNamespace(value="asr"),
        RERANK=SimpleNamespace(value="rerank"),
        VISION_RERANK=SimpleNamespace(value="vision_rerank"),
        VISION=SimpleNamespace(value="vision"),
        TTS=SimpleNamespace(value="tts"),
        OCR=SimpleNamespace(value="ocr"),
    )
    fake_constants.ModelTypeBinary = SimpleNamespace(OCR=SimpleNamespace(value=64))
    fake_constants.ActiveStatusEnum = SimpleNamespace(INACTIVE=SimpleNamespace(value="0"), ACTIVE=SimpleNamespace(value="1"))

    fake_model_utils = types.ModuleType("api.utils.model_utils")
    model_type_bits = {
        "chat": 1,
        "embedding": 2,
        "asr": 4,
        "speech2text": 4,
        "vision": 8,
        "image2text": 8,
        "rerank": 16,
        "tts": 32,
        "ocr": 64,
        "vision_retrieval": 128,
        "vision_rerank": 256,
    }
    fake_model_utils.calculate_model_type = lambda model_type: model_type_bits.get(
        model_type if isinstance(model_type, str) else model_type.value,
        0,
    )
    fake_model_utils.get_model_type_human = lambda model_type: [
        name for name, bit in model_type_bits.items() if name not in {"speech2text", "image2text"} and model_type & bit
    ]
    # OCR-from-env constants imported by tenant_model_service (upstream #15858/#15893).
    fake_constants.MINERU_ENV_KEYS = []
    fake_constants.MINERU_DEFAULT_CONFIG = {}
    fake_constants.PADDLEOCR_ENV_KEYS = []
    fake_constants.PADDLEOCR_DEFAULT_CONFIG = {}
    fake_constants.OPENDATALOADER_ENV_KEYS = []
    fake_constants.OPENDATALOADER_DEFAULT_CONFIG = {}
    # SoMark OCR constants imported by tenant_model_service (upstream #16482, v0.26.2).
    fake_constants.SOMARK_ENV_KEYS = []
    fake_constants.SOMARK_DEFAULT_CONFIG = {}

    fake_llm_service = types.ModuleType("api.db.services.llm_service")
    fake_llm_service.LLMService = SimpleNamespace(query=lambda **_kwargs: [])

    fake_tenant_llm_service = types.ModuleType("api.db.services.tenant_llm_service")
    fake_tenant_llm_service.TenantLLMService = SimpleNamespace(
        get_api_key=lambda *_args, **_kwargs: None,
        split_model_name_and_factory=lambda model_name: (model_name.split("@")[0], None),
        llm_id2llm_type=lambda _llm_id: "chat",
    )
    fake_tenant_llm_service.TenantService = SimpleNamespace(get_by_id=lambda _tenant_id: (False, None))
    fake_tenant_model_provider_service = types.ModuleType("api.db.services.tenant_model_provider_service")
    fake_tenant_model_provider_service.TenantModelProviderService = SimpleNamespace(
        get_by_tenant_id_and_provider_name=lambda *_args, **_kwargs: None,
        insert=lambda **_kwargs: None,
    )
    fake_tenant_model_instance_service = types.ModuleType("api.db.services.tenant_model_instance_service")
    fake_tenant_model_instance_service.TenantModelInstanceService = SimpleNamespace(
        get_by_provider_id_and_instance_name=lambda *_args, **_kwargs: None,
        get_by_provider_id_and_api_key=lambda *_args, **_kwargs: None,
        create_instance=lambda **_kwargs: 1,
    )
    fake_tenant_model_service = types.ModuleType("api.db.services.tenant_model_service")
    fake_tenant_model_service.TenantModelService = SimpleNamespace(
        get_by_provider_id_and_instance_id_and_model_type_and_model_name=lambda *_args, **_kwargs: None,
        insert=lambda **_kwargs: None,
    )

    for name, module in (
        ("api", api_pkg),
        ("api.db", api_db_pkg),
        ("api.db.services", api_db_services_pkg),
        ("api.db.joint_services", api_db_joint_pkg),
        ("api.utils", api_utils_pkg),
        ("api.utils.model_utils", fake_model_utils),
        ("common", common_pkg),
        ("common.settings", fake_settings),
        ("common.misc_utils", fake_misc_utils),
        ("common.constants", fake_constants),
        ("api.db.services.llm_service", fake_llm_service),
        ("api.db.services.tenant_llm_service", fake_tenant_llm_service),
        ("api.db.services.tenant_model_provider_service", fake_tenant_model_provider_service),
        ("api.db.services.tenant_model_instance_service", fake_tenant_model_instance_service),
        ("api.db.services.tenant_model_service", fake_tenant_model_service),
    ):
        monkeypatch.setitem(sys.modules, name, module)

    monkeypatch.setattr(common_pkg, "settings", fake_settings, raising=False)

    module_name = "ragflow_p1_test_tenant_model_service"
    sys.modules.pop(module_name, None)
    spec = importlib.util.spec_from_file_location(module_name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_get_text_generation_model_config_by_name_uses_chat_by_default(monkeypatch):
    tenant_model_service = _load_tenant_model_service(monkeypatch)
    calls = []

    monkeypatch.setattr(
        tenant_model_service.TenantLLMService,
        "llm_id2llm_type",
        lambda _llm_id: "chat",
    )

    def _fake_lookup(tenant_id, model_type, model_name):
        calls.append((tenant_id, model_type.value, model_name))
        return {"tenant_id": tenant_id, "model_type": model_type.value, "llm_name": model_name}

    monkeypatch.setattr(tenant_model_service, "get_model_config_by_type_and_name", _fake_lookup)

    config = tenant_model_service.get_text_generation_model_config_by_name(
        "tenant-1",
        "chat-model@VLLM",
    )

    assert config["model_type"] == "chat"
    assert calls == [("tenant-1", "chat", "chat-model@VLLM")]


def _default_lookup(monkeypatch, tenant, by_id=None):
    tenant_model_service = _load_tenant_model_service(monkeypatch)
    calls = []
    monkeypatch.setattr(tenant_model_service.TenantService, "get_by_id", lambda _tid: (True, tenant))
    monkeypatch.setattr(tenant_model_service, "get_model_config_by_id",
                        lambda tid, mt, mid: calls.append(("by_id", tid, mt, mid)) or by_id or {"llm_name": "by-id"})
    monkeypatch.setattr(tenant_model_service, "resolve_model_config",
                        lambda tid, mt, ref: calls.append(("by_ref", tid, mt, ref)) or {"llm_name": ref})
    return tenant_model_service, calls


def _tenant(**fields):
    base = dict(tenant_embd_id=None, embd_id="", vision_retrieval_id="", asr_id="", tenant_img2txt_id=None, img2txt_id="",
                tenant_llm_id=None, llm_id="", tenant_rerank_id=None, rerank_id="", vision_rerank_id="", tenant_tts_id=None,
                tts_id="")
    base.update(fields)
    return SimpleNamespace(**base)


# Go-lab register RC-23: the image2text default is the tenant's img2txt default (the VISION arm), so the grounder
# tier 3, the dialog-model fallback and expand_vision_hits (all LLMType.IMAGE2TEXT) no longer raise "Unknown model type".
def test_rc23_image2text_default_resolves_the_tenant_img2txt_model_by_id(monkeypatch):
    tms, calls = _default_lookup(monkeypatch, _tenant(tenant_img2txt_id="tm-1", img2txt_id="vlm@F"))
    image2text = tms.LLMType.IMAGE2TEXT
    assert tms.get_tenant_default_model_by_type("t1", image2text) == {"llm_name": "by-id"}
    assert calls == [("by_id", "t1", image2text, "tm-1")]


def test_rc23_image2text_default_by_name_and_as_a_string(monkeypatch):
    tms, calls = _default_lookup(monkeypatch, _tenant(img2txt_id="vlm@F"))
    assert tms.get_tenant_default_model_by_type("t1", "image2text") == {"llm_name": "vlm@F"}
    assert calls == [("by_ref", "t1", "image2text", "vlm@F")]


def test_rc23_image2text_without_a_default_says_so(monkeypatch):
    tms, _ = _default_lookup(monkeypatch, _tenant())
    try:
        tms.get_tenant_default_model_by_type("t1", "image2text")
    except Exception as exc:
        assert str(exc) == "No default image2text model is set."
    else:
        raise AssertionError("expected an exception")


def test_rc23_vision_default_unchanged(monkeypatch):
    tms, calls = _default_lookup(monkeypatch, _tenant(tenant_img2txt_id="tm-1", img2txt_id="vlm@F"))
    assert tms.get_tenant_default_model_by_type("t1", "vision") == {"llm_name": "by-id"}
    assert calls == [("by_id", "t1", "vision", "tm-1")]


# Same class (review of RC-23): rag/app/audio.py and the transcription route ask for LLMType.ASR, the canonical
# name of speech2text; both are the tenant's asr default.
def test_rc23_asr_default_resolves_the_tenant_asr_model(monkeypatch):
    for model_type in ("asr", "speech2text"):
        tms, calls = _default_lookup(monkeypatch, _tenant(asr_id="whisper@F"))
        assert tms.get_tenant_default_model_by_type("t1", model_type) == {"llm_name": "whisper@F"}
        assert calls == [("by_ref", "t1", model_type, "whisper@F")]


def test_get_text_generation_model_config_by_name_supports_image2text(monkeypatch):
    tenant_model_service = _load_tenant_model_service(monkeypatch)
    calls = []

    monkeypatch.setattr(
        tenant_model_service.TenantLLMService,
        "llm_id2llm_type",
        lambda _llm_id: "image2text",
    )

    def _fake_lookup(tenant_id, model_type, model_name):
        calls.append((tenant_id, model_type.value, model_name))
        return {"tenant_id": tenant_id, "model_type": model_type.value, "llm_name": model_name}

    monkeypatch.setattr(tenant_model_service, "get_model_config_by_type_and_name", _fake_lookup)

    config = tenant_model_service.get_text_generation_model_config_by_name(
        "tenant-1",
        "minicpm-v@VLLM",
    )

    assert config["model_type"] == "image2text"
    assert calls == [("tenant-1", "image2text", "minicpm-v@VLLM")]


def test_get_text_generation_model_config_by_name_rejects_non_text_models(monkeypatch):
    tenant_model_service = _load_tenant_model_service(monkeypatch)

    monkeypatch.setattr(
        tenant_model_service.TenantLLMService,
        "llm_id2llm_type",
        lambda _llm_id: "vision_retrieval",
    )

    try:
        tenant_model_service.get_text_generation_model_config_by_name(
            "tenant-1",
            "vision-model@VLLM",
        )
    except LookupError as exc:
        assert "expected chat or image2text" in str(exc)
    else:
        raise AssertionError("expected LookupError")


def test_non_chat_lookup_uses_factory_qualified_name_for_mangled_rows(monkeypatch):
    tenant_model_service = _load_tenant_model_service(monkeypatch)
    calls = []

    def _split(model_name):
        if model_name == "jinaai/jina-reranker-m0@VLLM":
            return "jinaai/jina-reranker-m0", "VLLM"
        return model_name, None

    def _get_api_key(tenant_id, model_name, model_type=None):
        calls.append((tenant_id, model_name, model_type))
        if (
            tenant_id == "tenant-1"
            and model_name == "jinaai/jina-reranker-m0@VLLM"
            and model_type == "rerank"
        ):
            return SimpleNamespace(
                to_dict=lambda: {
                    "api_key": "x",
                    "api_base": "http://reranker:8000",
                    "llm_factory": "VLLM",
                    "llm_name": "jinaai/jina-reranker-m0___VLLM",
                    "model_type": "rerank",
                }
            )
        return None

    monkeypatch.setattr(tenant_model_service.TenantLLMService, "split_model_name_and_factory", _split)
    monkeypatch.setattr(tenant_model_service.TenantLLMService, "get_api_key", _get_api_key)
    monkeypatch.setattr(
        tenant_model_service.TenantLLMService,
        "_decode_api_key_config",
        lambda api_key: (api_key, False, None),
        raising=False,
    )

    config = tenant_model_service.get_model_config_by_type_and_name(
        "tenant-1",
        "rerank",
        "jinaai/jina-reranker-m0@VLLM",
    )

    assert config["llm_factory"] == "VLLM"
    assert config["runtime_model_name"] == "jinaai/jina-reranker-m0___VLLM"
    assert calls[0] == ("tenant-1", "jinaai/jina-reranker-m0@VLLM", "rerank")


def test_ensure_ocr_provider_reloads_created_instance(monkeypatch):
    tenant_model_service = _load_tenant_model_service(monkeypatch)
    provider = SimpleNamespace(id="provider-1")
    instance = SimpleNamespace(id="instance-1", instance_name="mineru-from-env")
    config = {"MINERU_API_BASE": "http://mineru"}
    api_key = json.dumps(config)
    instance_lookups = []
    created_instances = []
    inserted_models = []

    monkeypatch.setattr(
        tenant_model_service.TenantModelProviderService,
        "get_by_tenant_id_and_provider_name",
        lambda tenant_id, provider_name: provider,
    )
    monkeypatch.setattr(
        tenant_model_service.TenantModelProviderService,
        "insert",
        lambda **kwargs: (_ for _ in ()).throw(AssertionError("provider already exists")),
    )

    def get_instance(provider_id, lookup_api_key):
        instance_lookups.append((provider_id, lookup_api_key))
        return None if len(instance_lookups) == 1 else instance

    monkeypatch.setattr(tenant_model_service.TenantModelInstanceService, "get_by_provider_id_and_api_key", get_instance)
    monkeypatch.setattr(
        tenant_model_service.TenantModelInstanceService,
        "create_instance",
        lambda **kwargs: created_instances.append(kwargs) or 1,
    )
    monkeypatch.setattr(
        tenant_model_service.TenantModelService,
        "get_by_provider_id_and_instance_id_and_model_type_and_model_name",
        lambda *args: None,
    )
    monkeypatch.setattr(
        tenant_model_service.TenantModelService,
        "insert",
        lambda **kwargs: inserted_models.append(kwargs),
    )

    result = tenant_model_service._ensure_ocr_provider_from_env(
        "tenant-1",
        "MinerU",
        "mineru-from-env",
        config,
    )

    assert result == "mineru-from-env@mineru-from-env@MinerU"
    assert instance_lookups == [("provider-1", api_key), ("provider-1", api_key)]
    assert created_instances == [
        {
            "provider_id": "provider-1",
            "instance_name": "mineru-from-env",
            "api_key": api_key,
            "extra": "{}",
        }
    ]
    assert inserted_models[0]["instance_id"] == "instance-1"


def test_clone_tenant_default_models_copies_rows_and_pointers(monkeypatch):
    """Seeding new users clones provider/instance/model rows with REMAPPED ids
    to the target tenant and mirrors the source tenant's default pointers.

    Upstream removed the registration seeder (#15860); this pins the fork's
    clone-based replacement so a rebase can't silently drop zero-setup models.
    """
    mod = _load_tenant_model_service(monkeypatch)

    provider = SimpleNamespace(id="P_SRC", provider_name="OpenAI-API-Compatible", tenant_id="src")
    instance = SimpleNamespace(id="I_SRC", instance_name="LLM", api_key='{"api_key":"sk-x"}', status="active", extra="{}")
    model = SimpleNamespace(id="M_SRC", model_name="deepseek", provider_id="P_SRC", instance_id="I_SRC", model_type="chat", status="active", extra="{}")
    source_tenant = SimpleNamespace(
        llm_id="deepseek@LLM@OpenAI-API-Compatible", embd_id="jina@default@HuggingFace",
        asr_id="", img2txt_id="qwen@d@X", rerank_id="rr@d@VLLM",
        vision_retrieval_id="vr@d@VLLM", vision_rerank_id="vrr@d@VLLM",
    )

    prov_inserts, inst_inserts, model_inserts, updates = [], [], [], []
    monkeypatch.setattr(mod, "TenantModelProviderService", SimpleNamespace(
        get_by_tenant_id=lambda tid: [provider] if tid == "src" else [],
        insert=lambda **kw: prov_inserts.append(kw),
    ))
    monkeypatch.setattr(mod, "TenantModelInstanceService", SimpleNamespace(
        get_all_by_provider_id=lambda pid: [instance] if pid == "P_SRC" else [],
        insert=lambda **kw: inst_inserts.append(kw),
    ))
    monkeypatch.setattr(mod, "TenantModelService", SimpleNamespace(
        get_models_by_instance_id=lambda iid: [model] if iid == "I_SRC" else [],
        insert=lambda **kw: model_inserts.append(kw),
    ))
    monkeypatch.setattr(mod, "TenantService", SimpleNamespace(
        get_by_id=lambda tid: (True, source_tenant),
        update_by_id=lambda tid, data: updates.append((tid, data)),
    ))

    cloned = mod.clone_tenant_default_models("target", "src")

    assert cloned == 1
    # provider row: new id, source's name, TARGET tenant
    assert len(prov_inserts) == 1
    assert prov_inserts[0]["tenant_id"] == "target"
    assert prov_inserts[0]["provider_name"] == "OpenAI-API-Compatible"
    new_pid = prov_inserts[0]["id"]
    assert new_pid != "P_SRC"
    # instance row: api_key/status/extra copied, provider_id remapped
    assert inst_inserts[0]["provider_id"] == new_pid
    assert inst_inserts[0]["api_key"] == '{"api_key":"sk-x"}'
    assert inst_inserts[0]["status"] == "active"
    new_iid = inst_inserts[0]["id"]
    assert new_iid != "I_SRC"
    # model row: provider_id + instance_id remapped
    assert model_inserts[0]["provider_id"] == new_pid
    assert model_inserts[0]["instance_id"] == new_iid
    assert model_inserts[0]["model_type"] == "chat"
    # default pointers mirrored to target
    assert len(updates) == 1 and updates[0][0] == "target"
    assert updates[0][1]["llm_id"] == "deepseek@LLM@OpenAI-API-Compatible"
    assert updates[0][1]["embd_id"] == "jina@default@HuggingFace"
    assert updates[0][1]["vision_rerank_id"] == "vrr@d@VLLM"


def test_clone_tenant_default_models_noops_when_source_is_target(monkeypatch):
    mod = _load_tenant_model_service(monkeypatch)
    assert mod.clone_tenant_default_models("same", "same") == 0
    assert mod.clone_tenant_default_models("t", "") == 0


def test_resolve_source_tenant_env_disable_and_explicit(monkeypatch):
    mod = _load_tenant_model_service(monkeypatch)
    monkeypatch.setenv("DEFAULT_LLM_SOURCE_TENANT_ID", "off")
    assert mod.resolve_default_llm_source_tenant_id(exclude_tenant_id="x") is None
    monkeypatch.setenv("DEFAULT_LLM_SOURCE_TENANT_ID", "tenant-admin")
    assert mod.resolve_default_llm_source_tenant_id(exclude_tenant_id="x") == "tenant-admin"
    # an explicit source that equals the new user is ignored (no self-seed)
    assert mod.resolve_default_llm_source_tenant_id(exclude_tenant_id="tenant-admin") is None


def test_get_vision_model_config_by_name_routes_by_ref_format(monkeypatch):
    # Invariant #40: canonical model@instance@provider refs resolve via the
    # provider-instance tables; legacy tenant_llm-era refs (bare, name@factory,
    # mangled name___factory@factory) go to the legacy resolver. The vision
    # save/ingest/query paths all ride this router — losing it re-mangles
    # dataset vision model ids back to legacy 3-part strings.
    mod = _load_tenant_model_service(monkeypatch)
    calls = []
    monkeypatch.setattr(
        mod,
        "get_model_config_from_provider_instance",
        lambda tenant_id, model_type, model_name: calls.append(("new", model_name)) or {"llm_name": "m"},
    )
    monkeypatch.setattr(
        mod,
        "get_model_config_by_type_and_name",
        lambda tenant_id, model_type, model_name: calls.append(("legacy", model_name)) or {"llm_name": "m"},
    )

    mod.get_vision_model_config_by_name("t", "vision_retrieval", "jinaai/jina-embeddings-v4@default@HuggingFace")
    mod.get_vision_model_config_by_name("t", "vision_retrieval", "jinaai/jina-embeddings-v4___HuggingFace@HuggingFace")
    mod.get_vision_model_config_by_name("t", "vision_retrieval", "bare-model-name")

    assert calls == [
        ("new", "jinaai/jina-embeddings-v4@default@HuggingFace"),
        ("legacy", "jinaai/jina-embeddings-v4___HuggingFace@HuggingFace"),
        ("legacy", "bare-model-name"),
    ]
