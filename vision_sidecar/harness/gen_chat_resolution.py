"""Fork-side oracle of the chat model resolution (Gate T, finding 51).

Runs the vendored `resolve_model_config(tenant, CHAT, llm_id)` unchanged over
in-memory stand-ins for the model tables and prints testdata/chat_resolution_cases.json:
each case's rows, reference and catalog, and the credential-free fields the fork
resolves (or that it fails). Go's ChatModelResolver is pinned against that file.
With the argument `image2text` it runs the vendored `get_model_config_by_id(tenant,
IMAGE2TEXT, id)` (the enrichment lane's resolver, artifact_enrichment.py:1039) over the
IMAGE2TEXT_CASES instead and prints testdata/image2text_resolution_cases.json, which pins
ChatModelResolver.Image2TextConfig. With the argument `image_default` it runs the vendored
`get_tenant_default_model_by_type(tenant, VISION)` (figure description, figure_parser.py:131) over the
IMAGE_DEFAULT_CASES, each with the tenant's tenant_img2txt_id (`tenant_model_id`) and img2txt_id (`ref`), and
prints testdata/image_default_resolution_cases.json, which pins ChatModelResolver.ImageDefaultConfig.

Run in the lab image (the audit hook is not installed, only the ORM guard):
    docker run --rm --network none --volumes-from ragflow-go-app-ingestor-1 --user 0:1000 \
      --cap-drop ALL --security-opt no-new-privileges --tmpfs /tmp -w /sidecar \
      --entrypoint /lab-python/bin/python ragflow-go-lab-app:local -B harness/gen_chat_resolution.py [image2text|image_default]
"""
import copy
import json
import sys
from types import SimpleNamespace

# Read before the bootstrap, which replaces sys.argv.
LANE = sys.argv[1] if len(sys.argv) > 1 else "chat"
if LANE not in ("chat", "image2text", "image_default"):
    raise SystemExit("usage: gen_chat_resolution.py [image2text|image_default]")
sys.path.insert(0, "/sidecar")
import canonical_bootstrap as b  # noqa: E402

b.isolate("index")
b.load_index_modules()
import importlib  # noqa: E402

svc = importlib.import_module("api.db.joint_services.tenant_model_service")
from api.utils.model_utils import calculate_model_type  # noqa: E402
from api.db.services.tenant_llm_service import TenantLLMService as RealTenantLLMService  # noqa: E402

CHAT, VISION, EMBEDDING, VISION_RETRIEVAL = 1, 8, 2, 128


def rows():
    return dict(
        providers=[dict(id="prov1", provider_name="OpenAI-API-Compatible", tenant_id="t1"),
                   dict(id="prov2", provider_name="OpenAI-API-Compatible", tenant_id="t2")],
        instances=[dict(id="inst1", instance_name="default", provider_id="prov1", api_key="", status="active",
                        extra=json.dumps({"base_url": "https://api.cloud.example/v1"}))],
        models=[dict(id="m1", model_name="gpt-x", provider_id="prov1", instance_id="inst1", model_type=CHAT,
                     status="active", extra="{}")],
        user_tenants=[], tenants=[])


FOREIGN_PROVIDER = [dict(id="prov1", provider_name="OpenAI-API-Compatible", tenant_id="t2")]


def membership(status="1", role="normal", tenant_status="1", swapped=False):
    """The user_tenant and tenant rows of P-PARSERS T2 pins R2 and R4: tenant t1 (the caller) joined tenant t2 (the
    provider's owner) unless one condition of the fork's get_joined_tenants_by_user_id is broken."""
    user, tenant = ("t2", "t1") if swapped else ("t1", "t2")
    return dict(user_tenants=[dict(id="ut1", user_id=user, tenant_id=tenant, role=role, status=status, invited_by="t2")],
                tenants=[dict(id="t1", status="1", parser_ids=""), dict(id="t2", status=tenant_status, parser_ids="")])


# P-PARSERS T2 U11: a provider of another tenant, by membership (R2 joined; R4 one condition broken each).
JOINED = [("R2 joined tenant's provider", membership()),
          ("R4 membership status 0", membership(status="0")),
          ("R4 membership role owner", membership(role="owner")),
          ("R4 joined tenant disabled", membership(tenant_status="0")),
          ("R4 membership the other way round", membership(swapped=True))]


def case(name, ref="gpt-x@default@OpenAI-API-Compatible", tenant="t1", catalog=None, instance=None, model=None,
         model_extra=None, instance_extra=None, **extra_rows):
    data = rows()
    if instance:
        data["instances"][0].update(instance)
    if model:
        data["models"][0].update(model)
    if model_extra is not None:
        data["models"][0]["extra"] = model_extra if isinstance(model_extra, str) else json.dumps(model_extra)
    if instance_extra is not None:
        data["instances"][0]["extra"] = instance_extra if isinstance(instance_extra, str) else json.dumps(instance_extra)
    for key, value in extra_rows.items():
        data[key] = value
    return dict(name=name, tenant=tenant, ref=ref, rows=data, catalog=catalog or {})


BASE = "https://api.cloud.example/v1"
CASES = [
    case("provider path, defaults"),
    case("provider path, model extra", model_extra=dict(max_tokens=4096, runtime_model_name="gpt-x-rt", profile="p1", is_tools=True)),
    case("catalog max_tokens", catalog={"OpenAI-API-Compatible": {"gpt-x": 32000}}),
    case("catalog lists another model", catalog={"OpenAI-API-Compatible": {"other": 32000}}),
    case("model extra beats the catalog", model_extra=dict(max_tokens=100), catalog={"OpenAI-API-Compatible": {"gpt-x": 32000}}),
    case("zero max_tokens falls to the catalog", model_extra=dict(max_tokens=0), catalog={"OpenAI-API-Compatible": {"gpt-x": 32000}}),
    case("instance extra: runtime name, profile, is_tools",
         instance_extra=dict(base_url=BASE, runtime_model_name="inst-rt", profile="inst-p", is_tools=True)),
    case("model extra beats instance extra",
         instance_extra=dict(base_url=BASE, runtime_model_name="inst-rt", profile="inst-p", is_tools=True),
         model_extra=dict(runtime_model_name="model-rt", profile="model-p", is_tools=False)),
    case("explicit null profile on the model wins", instance_extra=dict(base_url=BASE, profile="inst-p"), model_extra=dict(profile=None)),
    case("explicit null is_tools on the model wins", instance=dict(api_key=json.dumps(dict(api_key="k", is_tools=True))),
         model_extra=dict(is_tools=None)),
    case("is_tools from the stored key", instance=dict(api_key=json.dumps(dict(api_key="k", is_tools=True)))),
    case("is_tools false from the stored key", instance=dict(api_key=json.dumps(dict(is_tools=False)))),
    case("instance is_tools beats the stored key", instance=dict(api_key=json.dumps(dict(api_key="k", is_tools=True))),
         instance_extra=dict(base_url=BASE, is_tools=False)),
    case("plain stored key", instance=dict(api_key="sk-secret")),
    case("model extra that is not json is empty on this path", model_extra="{"),
    case("two-part reference uses the default instance", ref="gpt-x@OpenAI-API-Compatible"),
    case("default instance falls back to the only active one", instance=dict(instance_name="main")),
    case("@ inside the model name", ref="gpt@q8@default@OpenAI-API-Compatible", model=dict(model_name="gpt@q8")),
    case("image2text-only model is a chat model", model=dict(model_type=VISION)),
    case("chat and image2text bits", model=dict(model_type=CHAT | VISION)),
    case("chat and embedding bits", model=dict(model_type=CHAT | EMBEDDING)),
    case("no base_url", instance_extra={}),
    case("empty profile string", model_extra=dict(profile="")),
    case("empty profile string on the instance", instance_extra=dict(base_url=BASE, profile="")),
    case("runtime name with surrounding spaces", model_extra=dict(runtime_model_name=" rt ")),
    case("blank runtime name is kept", model_extra=dict(runtime_model_name="  ")),
    case("empty runtime name falls to the model name", model_extra=dict(runtime_model_name="")),
    case("model name with surrounding spaces", ref=" gpt-x @default@OpenAI-API-Compatible", model=dict(model_name=" gpt-x ")),
    case("provider spelled in another case, catalog under the stored name", ref="gpt-x@default@openai-api-compatible",
         catalog={"OpenAI-API-Compatible": {"gpt-x": 32000}}),
    case("provider spelled in another case, catalog under the reference spelling", ref="gpt-x@default@openai-api-compatible",
         catalog={"openai-api-compatible": {"gpt-x": 32000}}),
    case("provider spelled in another case, model extra wins", ref="gpt-x@default@openai-api-compatible",
         model_extra=dict(max_tokens=100), catalog={"openai-api-compatible": {"gpt-x": 32000}}),
    # by tenant_model id (no '@')
    case("by id", ref="m1"),
    case("by id, defaults ignore the catalog", ref="m1", catalog={"OpenAI-API-Compatible": {"gpt-x": 32000}}),
    case("by id, model extra", ref="m1", model_extra=dict(max_tokens=2048, runtime_model_name="rt", profile="p", is_tools=True)),
    case("by id, instance is_tools is not consulted", ref="m1", instance_extra=dict(base_url=BASE, is_tools=True)),
    case("by id, stored key is_tools", ref="m1", instance=dict(api_key=json.dumps(dict(api_key="k", is_tools=True)))),
    case("by id, profile from the instance", ref="m1", instance_extra=dict(base_url=BASE, profile="inst-p", runtime_model_name="inst-rt")),
    # refusals the fork shares
    case("bare unknown name", ref="gpt-x"),
    case("unknown model", ref="other@default@OpenAI-API-Compatible"),
    case("unknown instance", ref="gpt-x@other@OpenAI-API-Compatible"),
    case("unknown provider", ref="gpt-x@default@Other"),
    case("another tenant", tenant="t2"),
    case("disabled model", model=dict(status="inactive")),
    case("unsupported model", model=dict(status="unsupported")),
    case("embedding-only model", model=dict(model_type=EMBEDDING)),
    case("vision_retrieval-only model", model=dict(model_type=VISION_RETRIEVAL)),
    case("instance extra that is not json", instance_extra="{"),
    case("by id, disabled", ref="m1", model=dict(status="inactive")),
    case("by id, embedding-only", ref="m1", model=dict(model_type=EMBEDDING)),
    case("by id, image2text-only (no fallback by id)", ref="m1", model=dict(model_type=VISION)),
    case("by id, model extra that is not json", ref="m1", model_extra="{"),
    case("by id, provider of another tenant", ref="m1",
         providers=[dict(id="prov1", provider_name="OpenAI-API-Compatible", tenant_id="t2")]),
] + [case("by id, " + name, ref="m1", providers=FOREIGN_PROVIDER, **rows_) for name, rows_ in JOINED]

# The lane's model: a tenant_model id (the dataset picker, TCM-shaped 32 hex) resolved by id with the image2text
# capability (calculate_model_type("image2text") is the vision bit).
VLM_ID = "62812a38b00c11f1b27127838a5dd4f4"


def vlm_case(name, model=None, **kwargs):
    return case(name, ref=kwargs.pop("ref", VLM_ID), model=dict(dict(id=VLM_ID, model_name="vlm-x", model_type=VISION), **(model or {})),
                **kwargs)


IMAGE2TEXT_CASES = [
    vlm_case("tcm shape: image2text bit, defaults"),
    vlm_case("defaults ignore the catalog", catalog={"OpenAI-API-Compatible": {"vlm-x": 32000}}),
    vlm_case("model extra", model_extra=dict(max_tokens=2048, runtime_model_name="rt", profile="p", is_tools=True)),
    vlm_case("zero max_tokens falls to 8192", model_extra=dict(max_tokens=0)),
    vlm_case("instance is_tools is not consulted", instance_extra=dict(base_url=BASE, is_tools=True)),
    vlm_case("stored key is_tools", instance=dict(api_key=json.dumps(dict(api_key="k", is_tools=True)))),
    vlm_case("plain stored key", instance=dict(api_key="sk-secret")),
    vlm_case("profile and runtime name from the instance", instance_extra=dict(base_url=BASE, profile="inst-p", runtime_model_name="inst-rt")),
    vlm_case("explicit null profile on the model wins", instance_extra=dict(base_url=BASE, profile="inst-p"), model_extra=dict(profile=None)),
    vlm_case("no base_url", instance_extra={}),
    vlm_case("chat and image2text bits", model=dict(model_type=CHAT | VISION)),
    vlm_case("chat-only model", model=dict(model_type=CHAT)),
    vlm_case("vision_retrieval-only model", model=dict(model_type=VISION_RETRIEVAL)),
    vlm_case("embedding-only model", model=dict(model_type=EMBEDDING)),
    vlm_case("disabled model", model=dict(status="inactive")),
    vlm_case("unsupported model", model=dict(status="unsupported")),
    vlm_case("provider of another tenant", providers=[dict(id="prov1", provider_name="OpenAI-API-Compatible", tenant_id="t2")]),
] + [vlm_case(name, providers=FOREIGN_PROVIDER, **rows_) for name, rows_ in JOINED] + [
    vlm_case("unknown id", ref="0123456789abcdef0123456789abcdef"),
    vlm_case("model name reference is no id", ref="vlm-x@default@OpenAI-API-Compatible"),
    vlm_case("model extra that is not json", model_extra="{"),
    vlm_case("instance extra that is not json", instance_extra="{"),
]

# The tenant's image default (figure description): tenant_img2txt_id (`tenant_model_id`) and img2txt_id (`ref`), as
# get_tenant_default_model_by_type(tenant, VISION) reads them; the T1 design's pins R1 to R12 name the cases.
IMG_ID = "7a3c2e10b00c11f1b27127838a5dd4f4"
OLD_ID = "0b1d2e10b00c11f1b27127838a5dd4f4"
FOREIGN_ID = "9f8e2e10b00c11f1b27127838a5dd4f4"
IMG_NAME = "vlm-x@default@OpenAI-API-Compatible"
PAYLOAD = json.dumps(dict(region="x"))


def img_case(name, ref=IMG_NAME, tenant_model_id=None, model=None, **kwargs):
    item = case(name, ref=ref, model=dict(dict(id=IMG_ID, model_name="vlm-x", model_type=VISION), **(model or {})), **kwargs)
    item["tenant_model_id"] = tenant_model_id
    return item


def img_row(**fields):
    return dict(dict(id=IMG_ID, model_name="vlm-x", provider_id="prov1", instance_id="inst1", model_type=VISION,
                     status="active", extra="{}"), **fields)


IMAGE_DEFAULT_CASES = [
    img_case("R1 default unset", ref=""),
    img_case("R1 default unset, id set", ref="", tenant_model_id=IMG_ID),
    img_case("R2 by id: vision bit", tenant_model_id=IMG_ID),
    img_case("R2 by id: chat and vision bits", tenant_model_id=IMG_ID, model=dict(model_type=CHAT | VISION)),
    img_case("R2 by id: bits 13", tenant_model_id=IMG_ID, model=dict(model_type=13)),
    img_case("R2 by id wins over a name that names nothing", ref="other@default@Other", tenant_model_id=IMG_ID),
    img_case("R2 by id: model extra", tenant_model_id=IMG_ID,
             model_extra=dict(max_tokens=2048, runtime_model_name="rt", profile="p", is_tools=True)),
    img_case("R2 by id: catalog ignored", tenant_model_id=IMG_ID, catalog={"OpenAI-API-Compatible": {"vlm-x": 32000}}),
    img_case("R3 composite name, defaults"),
    img_case("R3 composite name, catalog max_tokens", catalog={"OpenAI-API-Compatible": {"vlm-x": 32000}}),
    img_case("R3 composite name, model extra beats the catalog", model_extra=dict(max_tokens=100),
             catalog={"OpenAI-API-Compatible": {"vlm-x": 32000}}),
    img_case("R3 composite name, instance extra", instance_extra=dict(base_url=BASE, runtime_model_name="inst-rt",
                                                                       profile="inst-p", is_tools=True)),
    img_case("R3 two-part name uses the default instance", ref="vlm-x@OpenAI-API-Compatible"),
    img_case("R3 composite name, plain stored key", instance=dict(api_key="sk-secret")),
    img_case("R3 composite name, is_tools from the stored key", instance=dict(api_key=json.dumps(dict(api_key="k", is_tools=True)))),
    img_case("R4 stale id: no row, the name resolves", tenant_model_id=OLD_ID),
    img_case("R4 stale id: disabled row, the name resolves", tenant_model_id=OLD_ID,
             models=[img_row(id=OLD_ID, model_name="old-vlm", status="inactive"), img_row()]),
    img_case("R4 stale id: chat-only row, the name resolves", tenant_model_id=OLD_ID,
             models=[img_row(id=OLD_ID, model_name="old-chat", model_type=CHAT), img_row()]),
    img_case("R4 stale id: unsupported row, the name resolves", tenant_model_id=OLD_ID,
             models=[img_row(id=OLD_ID, model_name="old-vlm", status="unsupported"), img_row()]),
    img_case("R5 id row with a model extra that is not json; the name is not tried", tenant_model_id=IMG_ID, model_extra="{"),
    img_case("R5 id row with an instance extra that is not json", tenant_model_id=IMG_ID, instance_extra="{"),
    img_case("R5 name step: model extra that is not json is empty there", model_extra="{"),
    img_case("R6 name of a chat-only model", model=dict(model_type=CHAT)),
    img_case("R6 by id and by name, chat-only", tenant_model_id=IMG_ID, model=dict(model_type=CHAT)),
    img_case("R7 unknown provider", ref="vlm-x@default@Other"),
    img_case("R7 unknown instance", ref="vlm-x@other@OpenAI-API-Compatible"),
    img_case("R7 unknown model", ref="other@default@OpenAI-API-Compatible"),
    img_case("R7 a name without @", ref="vlm-x"),
    img_case("R7 a name of spaces only", ref="   "),
    img_case("R7 disabled model by name", model=dict(status="inactive")),
    img_case("R7 unsupported model by name", model=dict(status="unsupported")),
    img_case("R7 embedding-only model", model=dict(model_type=EMBEDDING)),
    img_case("R7 instance extra that is not json, by name", instance_extra="{"),
    img_case("R8 id step: payload key", tenant_model_id=IMG_ID, instance=dict(api_key=PAYLOAD)),
    img_case("R8 provider-instance step: payload key", instance=dict(api_key=PAYLOAD)),
    img_case("R8c id step: payload key and an instance extra that is not json", tenant_model_id=IMG_ID,
             instance=dict(api_key=PAYLOAD), instance_extra="{"),
    img_case("R8d id step: payload key and a model extra that is not json", tenant_model_id=IMG_ID,
             instance=dict(api_key=PAYLOAD), model_extra="{"),
    img_case("R8e provider-instance step: payload key and an instance extra that is not json",
             instance=dict(api_key=PAYLOAD), instance_extra="{"),
    img_case("R8f provider-instance step: payload key and a model extra that is not json",
             instance=dict(api_key=PAYLOAD), model_extra="{"),
    img_case("R8b id row of another tenant's provider, the name resolves", tenant_model_id=FOREIGN_ID,
             instances=[dict(id="inst1", instance_name="default", provider_id="prov1", api_key="", status="active",
                             extra=json.dumps({"base_url": BASE})),
                        dict(id="inst2", instance_name="default", provider_id="prov2", api_key="", status="active",
                             extra=json.dumps({"base_url": "https://foreign.example/v1"}))],
             models=[img_row(id=FOREIGN_ID, provider_id="prov2", instance_id="inst2"), img_row()]),
] + [img_case("R8b-U11 id row of a provider of another tenant: " + name, tenant_model_id=FOREIGN_ID,
                instances=[dict(id="inst1", instance_name="default", provider_id="prov1", api_key="", status="active",
                                extra=json.dumps({"base_url": BASE})),
                           dict(id="inst2", instance_name="default", provider_id="prov2", api_key="", status="active",
                                extra=json.dumps({"base_url": "https://foreign.example/v1"}))],
                models=[img_row(id=FOREIGN_ID, provider_id="prov2", instance_id="inst2"), img_row()], **rows_)
     for name, rows_ in JOINED] + [
    img_case("R10 default instance falls back to the only active one", ref="vlm-x@OpenAI-API-Compatible",
             instance=dict(instance_name="main")),
    img_case("R11 img2txt_id holds a tenant_model id", ref=IMG_ID),
    img_case("R12 catalog max_tokens 0 on the provider-instance step", catalog={"OpenAI-API-Compatible": {"vlm-x": 0}}),
]


class Table:
    def __init__(self, items):
        self.items = [SimpleNamespace(**item) for item in items]

    def one(self, predicate):
        for item in self.items:
            if predicate(item):
                return item
        return None


def install(case_rows, catalog, tenant, defaults=None):
    providers, instances, models = Table(case_rows["providers"]), Table(case_rows["instances"]), Table(case_rows["models"])
    user_tenants, tenants = Table(case_rows["user_tenants"]), Table(case_rows["tenants"])

    class ProviderService:
        @staticmethod
        def get_by_tenant_id_and_provider_name(tenant_id, name):
            # The production table compares provider names case-insensitively (MySQL's default
            # collation), so a reference may spell the provider in another case than the row.
            return providers.one(lambda p: p.tenant_id == tenant_id and p.provider_name.lower() == name.lower())

        @staticmethod
        def get_by_id(id):
            row = providers.one(lambda p: p.id == id)
            return (row is not None), row

    class InstanceService:
        @staticmethod
        def get_by_provider_id_and_instance_name(provider_id, name):
            return instances.one(lambda i: i.provider_id == provider_id and i.instance_name == name)

        @staticmethod
        def get_all_by_provider_id(provider_id):
            return [i for i in instances.items if i.provider_id == provider_id]

        @staticmethod
        def get_by_id(id):
            row = instances.one(lambda i: i.id == id)
            return (row is not None), row

    class ModelService:
        @staticmethod
        def get_by_id(id):
            row = models.one(lambda m: m.id == id)
            return (row is not None), row

        @staticmethod
        def get_by_provider_id_and_instance_id_and_model_type_and_model_name(provider_id, instance_id, model_type, name):
            if isinstance(model_type, str):
                model_type = calculate_model_type([model_type])
            return models.one(lambda m: m.provider_id == provider_id and m.instance_id == instance_id
                              and m.model_type & model_type > 0 and m.model_name == name)

    class TenantService:
        @staticmethod
        def get_joined_tenants_by_user_id(user_id):
            # The fork query's conditions (user_service.py:229-236): a user_tenant row for the user with status "1"
            # and role "normal", joined to a tenant with status "1".
            return [dict(tenant_id=t.id) for t in tenants.items if t.status == "1" and any(
                u.tenant_id == t.id and u.user_id == user_id and u.status == "1" and u.role == "normal"
                for u in user_tenants.items)]

        @staticmethod
        def get_by_id(tenant_id):
            # The tenant row's default image columns (image_default lane only).
            if defaults is None or tenant_id != tenant:
                return False, None
            return True, SimpleNamespace(**defaults)

    class TenantLLMService:
        _decode_api_key_config = staticmethod(RealTenantLLMService._decode_api_key_config)
        split_model_name_and_factory = staticmethod(RealTenantLLMService.split_model_name_and_factory)

        @staticmethod
        def get_by_id(id):
            return False, None

        @staticmethod
        def get_api_key(*args, **kwargs):
            return None

    svc.TenantModelProviderService, svc.TenantModelInstanceService = ProviderService, InstanceService
    svc.TenantModelService, svc.TenantService, svc.TenantLLMService = ModelService, TenantService, TenantLLMService
    svc.settings.FACTORY_LLM_INFOS = [dict(name=provider, llm=[dict(llm_name=name, max_tokens=tokens) for name, tokens in models_.items()])
                                      for provider, models_ in catalog.items()]


FIELDS = ("llm_factory", "llm_name", "api_base", "model_type", "is_tools", "max_tokens", "runtime_model_name", "profile")
from common.constants import LLMType  # noqa: E402

output = []
for item in {"image2text": IMAGE2TEXT_CASES, "image_default": IMAGE_DEFAULT_CASES}.get(LANE, CASES):
    defaults = dict(tenant_img2txt_id=item["tenant_model_id"], img2txt_id=item["ref"]) if LANE == "image_default" else None
    install(item["rows"], item["catalog"], item["tenant"], defaults)
    result = dict(item)
    try:
        if LANE == "image2text":
            config = svc.get_model_config_by_id(item["tenant"], LLMType.IMAGE2TEXT, item["ref"])
        elif LANE == "image_default":
            config = svc.get_tenant_default_model_by_type(item["tenant"], LLMType.VISION)
        else:
            config = svc.resolve_model_config(item["tenant"], "chat", item["ref"])
        result["fork"] = {key: config.get(key) for key in FIELDS}
        result["fork_payload"] = "api_key_payload" in config
    except Exception as error:
        result["fork"] = None
        result["fork_error"] = type(error).__name__
    output.append(result)
print(json.dumps(output, ensure_ascii=False, indent=1, sort_keys=True))
