"""Plan mode (fork-plan.v1): the fork's own parse-task split and an admission verdict.

Runs the vendored fork's queue_tasks (api/db/services/task_service.py:585-766)
unchanged. Its side effects are replaced by recording adapters bound on the
task_service module's globals; every other call stays denied. The task rows
queue_tasks inserts are the plan. Nothing here contacts a database, Redis,
object storage, a document store or the network.
"""
import copy
import json
import re

from canonical import (BoundaryError, Closed, LOCAL_LAYOUT_PARSERS, MAX_CHAT_REF, MAX_INPUT, MAX_OUTPUT, SideEffectDenied,
                       _constant, _pairs, chat_llm_id, describes_figures, fields, finite_tree, generation_fields, identifier, is_epub,
                       llm_extras, read_source, unusable_chat_llm_id, verdict_chat_llm_id)
from canonical_index import SPLADE_MODEL, toc_requested

SCHEMA = "fork-plan.v1"
PROFILE = "fork-python-v1"
REQUEST_FIELDS = ("schema", "request_id", "profile", "scope", "source", "doc", "kb_parser_config",
                  "chunking_config", "composite_models", "vision_generation")
DOC_FIELDS = ("id", "kb_id", "name", "type", "parser_id", "parser_config", "size", "location")
# DocumentService.get_chunking_config (document_service.py:1296-1318).
CHUNKING_FIELDS = ("id", "kb_id", "parser_id", "parser_config", "size", "content_hash", "language", "embd_id",
                   "tenant_id", "img2txt_id", "asr_id", "llm_id")
# The storage address queue_tasks receives; only the plan's own source resolves.
SOURCE_BUCKET = "plan-source"
# DocumentService.run queues every parse at priority 0 (document_service.py:1998).
PRIORITY = 0
# The progress_msg queue_tasks gives a document with no parse task, after its
# HH:MM:SS prefix (task_service.py:728-734, invariant 170).
NOTHING_TO_PARSE = "Nothing to parse: the document has no readable pages or rows in the configured range."
_NOTHING_TO_PARSE_MSG = re.compile(r"\d{2}:\d{2}:\d{2} " + re.escape(NOTHING_TO_PARSE))
MAX_RANGES = 100000
# The settings Go records per dataset (the gateway's visionSettingKeys).
VISION_SETTING_KEYS = ("vision_quantization", "vision_sparse_mode", "vision_sparse_model_id", "vision_retrieval_id")
# The artifact-enrichment verdict Go records on the follow-up row (visioncanonical.PlanEnrichment).
ENRICHMENT_FIELDS = ("enabled", "expected_version", "vlm_model", "vision_for_doc")
# expected_artifact_enrichment_version fits the 32-char document column. The VLM model is the dataset's pick as
# stored (the fork accepts any string; the web picker falls back to model@instance@provider): bounded text, and a
# tenant_model id whenever the lane would run, else the plan carries REFUSAL_VLM_MODEL (visioncanonical mirrors both).
_ENRICHMENT_VERSION = re.compile(r"[0-9A-Za-z.]{1,32}")
_VLM_MODEL_TEXT = re.compile(r"[^\x00-\x1f\x7f]{0,255}")
_TENANT_MODEL_ID = re.compile(r"[0-9a-f]{32}")
REFUSAL_VLM_MODEL = "artifact_enrichment_vlm_model"
_LABEL = re.compile(r"[^\x00-\x1f\x7f]{1,128}")


def read_plan_request(blob):
    if len(blob) > MAX_INPUT:
        raise BoundaryError("input_limit")
    try:
        request = json.loads(blob.decode("utf-8"), object_pairs_hook=_pairs, parse_constant=_constant)
    except (ValueError, UnicodeError, RecursionError) as error:
        raise BoundaryError("invalid_json") from error
    finite_tree(request)
    # vision_generation: the run's or the backfill's snapshot, the stamp queue_tasks gives every row (P-RC267 U4).
    generation_fields(request, REQUEST_FIELDS)
    if request["schema"] != SCHEMA or request["profile"] != PROFILE:
        raise BoundaryError("schema_profile")
    identifier(request["request_id"])
    scope = request["scope"]
    fields(scope, ("tenant_id", "kb_id", "doc_id", "generation"))
    for value in scope.values():
        identifier(value)
    binary = read_source(request["source"])

    doc = request["doc"]
    check_doc(doc, scope, request["kb_parser_config"])
    if doc["name"] != request["source"]["name"] or type(doc["size"]) is not int or doc["size"] != len(binary):
        raise BoundaryError("doc_source")
    check_chunking(request["chunking_config"], doc, scope)

    # Go marshals an empty map as null; both mean no composite model ids.
    if request["composite_models"] is None:
        request["composite_models"] = {}
    models = request["composite_models"]
    if not isinstance(models, dict) or any(
            len(key) != 32 or not isinstance(value, str) or not 1 <= len(value) <= 256 for key, value in models.items()):
        raise BoundaryError("composite_models")
    return request, binary


def check_doc(doc, scope, kb_parser_config):
    """The document record and the dataset config every mode that judges a document reads (plan mode and admit
    mode, ADMIT.md); `scope` needs `kb_id` and `doc_id`."""
    fields(doc, DOC_FIELDS)
    if doc["id"] != scope["doc_id"] or doc["kb_id"] != scope["kb_id"]:
        raise BoundaryError("doc_scope")
    # The fork FileType value string (api/db/__init__.py:40-47); compared, never mapped.
    if not isinstance(doc["type"], str) or not re.fullmatch(r"[a-z]{1,32}", doc["type"]):
        raise BoundaryError("doc_type")
    if not isinstance(doc["parser_id"], str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", doc["parser_id"]):
        raise BoundaryError("doc_parser")
    if not isinstance(doc["parser_config"], dict):
        raise BoundaryError("doc_config")
    if not isinstance(doc["location"], str) or len(doc["location"]) > 1024:
        raise BoundaryError("doc_location")
    if not isinstance(kb_parser_config, dict):
        raise BoundaryError("kb_config")


def check_chunking(config, doc, scope):
    """DocumentService.get_chunking_config's record against the document record (both modes); `scope` needs
    `tenant_id`, `kb_id` and `doc_id`."""
    fields(config, CHUNKING_FIELDS)
    if config["id"] != scope["doc_id"] or config["kb_id"] != scope["kb_id"] or config["tenant_id"] != scope["tenant_id"]:
        raise BoundaryError("chunking_scope")
    # Both records come from the same document row; a disagreement is a caller bug.
    if (config["parser_id"] != doc["parser_id"] or config["parser_config"] != doc["parser_config"]
            or type(config["size"]) is not int or config["size"] != doc["size"]):
        raise BoundaryError("chunking_document")
    # The digest hashes str(value) of every field, so None and "" differ: never coerce.
    if any(not (value is None or isinstance(value, str)) for key, value in config.items()
           if key not in ("parser_config", "size")):
        raise BoundaryError("chunking_config")


class SourceStorage(Closed):
    """settings.STORAGE_IMPL: only the plan's own source is readable."""

    def __init__(self, name, binary):
        self.name = name
        self.binary = binary

    def get(self, bucket, fnm, **kwargs):
        if (bucket, fnm) != (SOURCE_BUCKET, self.name):
            raise SideEffectDenied("object_read")
        return self.binary


class DeniedDocStore(Closed):
    """settings.docStoreConn: queue_tasks deletes previous chunk ids only when
    prev_tasks is non-empty (task_service.py:712-718), which get_tasks never returns."""

    def delete(self, *args, **kwargs):
        raise SideEffectDenied("chunk_delete_denied")


class PlanRecorder:
    """Recording adapters for queue_tasks' side effects."""

    def __init__(self, request, binary, fork):
        self.request = request
        self.doc_id = request["scope"]["doc_id"]
        self.kb_id = request["scope"]["kb_id"]
        self.fork = fork
        ts = fork["task_service"]
        self.pending_key = ts._doc_chunking_pending_key(self.doc_id)
        self.aborted_key = ts._doc_chunking_aborted_key(self.doc_id)
        self.inserts = []
        self.doc_updates = []
        self.count_resets = []
        self.begun = 0
        self.redis = []
        self.messages = []
        self.storage = SourceStorage(request["source"]["name"], binary)

    def _doc(self, doc_id):
        if doc_id != self.doc_id:
            raise SideEffectDenied("document_scope")

    # DocumentService (task_service.py:673, 722, 728, 739)
    def get_chunking_config(self, doc_id):
        self._doc(doc_id)
        # queue_tasks deletes raptor/graphrag from parser_config while hashing.
        return copy.deepcopy(self.request["chunking_config"])

    def reset_chunk_counts(self, doc_id, chunk_num, token_num):
        self._doc(doc_id)
        self.count_resets.append((chunk_num, token_num))

    def update_by_id(self, doc_id, data):
        self._doc(doc_id)
        self.doc_updates.append(copy.deepcopy(data))
        return True

    def begin2parse(self, doc_id, *args, **kwargs):
        self._doc(doc_id)
        self.begun += 1

    # TaskService (task_service.py:689)
    def get_tasks(self, doc_id):
        self._doc(doc_id)
        # Reuse is unreachable under the upstream lifecycle: a rerun deletes the
        # document's task rows before queue_tasks (docs/develop/audits/
        # go_applier_20261003/fork_lifecycle_map.md section 4.1 step 4), so
        # prev_tasks is None and no reuse, filter_delete or chunk-id delete runs.
        # Those calls stay denied.
        return None

    # KnowledgebaseService.get_vision_state (task_service.py:807): the rows' vision_generation stamp and the reuse
    # gate's settings, from the request (the caller's snapshot).
    def get_vision_state(self, kb_id):
        if kb_id != self.kb_id:
            raise SideEffectDenied("kb_scope")
        return copy.deepcopy(self.request["kb_parser_config"]) or {}, self.request["vision_generation"]

    # bulk_insert_into_db (task_service.py:738)
    def bulk_insert(self, model, data_source, replace_on_conflict=False):
        if model is not self.fork["task_service"].Task:
            raise SideEffectDenied("insert_model")
        rows = copy.deepcopy(list(data_source))
        if any(row.get("doc_id") != self.doc_id for row in rows):
            raise SideEffectDenied("document_scope")
        self.inserts.append(rows)

    # get_composite_model_name_by_id (task_service.py:635)
    def composite_name(self, model_id):
        try:
            return self.request["composite_models"][model_id]
        except KeyError:
            raise LookupError(model_id) from None

    # REDIS_CONN: seed/abort counters (task_service.py:77-112) and queue_product (:755)
    def redis_delete(self, key):
        if key not in (self.pending_key, self.aborted_key):
            raise SideEffectDenied("redis_key")
        self.redis.append(("delete", key))
        return 1

    def redis_set(self, key, value, exp=None, **kwargs):
        if key not in (self.pending_key, self.aborted_key):
            raise SideEffectDenied("redis_key")
        self.redis.append(("set", key, value))
        return True

    def queue_product(self, queue, message):
        self.messages.append((queue, copy.deepcopy(message)))
        return True

    def install(self):
        ts = self.fork["task_service"]
        settings = self.fork["settings"]
        if ts.settings is not settings:
            raise BoundaryError("executor_origin")
        settings.STORAGE_IMPL = self.storage
        settings.docStoreConn = DeniedDocStore()

        class Documents(Closed):
            get_chunking_config = staticmethod(self.get_chunking_config)
            reset_chunk_counts = staticmethod(self.reset_chunk_counts)
            update_by_id = staticmethod(self.update_by_id)
            begin2parse = staticmethod(self.begin2parse)

        class Tasks(Closed):
            get_tasks = staticmethod(self.get_tasks)

        class Knowledgebases(Closed):
            get_vision_state = staticmethod(self.get_vision_state)

        class Redis(Closed):
            delete = staticmethod(self.redis_delete)
            set = staticmethod(self.redis_set)
            queue_product = staticmethod(self.queue_product)

        ts.DocumentService = Documents()
        ts.TaskService = Tasks()
        ts.KnowledgebaseService = Knowledgebases()
        ts.REDIS_CONN = Redis()
        ts.bulk_insert_into_db = self.bulk_insert
        ts.get_composite_model_name_by_id = self.composite_name

    def ranges(self):
        """The inserted task rows in queue_tasks order, checked against what it queued.

        queue_tasks first resets the document's counts to what the reused tasks hold; reuse
        is unreachable here, so exactly (0, 0). A document with no parse task is then failed
        with the fork's message and nothing else happens: no rows, no begin2parse, no seed,
        no message. That is a valid empty plan (the caller fails the run), and anything
        short of that exact record fails closed."""
        if self.count_resets != [(0, 0)]:
            raise BoundaryError("plan_record")
        if not self.inserts:
            fail = self.doc_updates[0] if len(self.doc_updates) == 1 else None
            if (self.begun or self.redis or self.messages or fail is None
                    or set(fail) != {"run", "progress", "progress_msg"}
                    or fail["run"] != self.fork["task_service"].TaskStatus.FAIL.value
                    or type(fail["progress"]) is not int or fail["progress"] != -1
                    or not isinstance(fail["progress_msg"], str)
                    or not _NOTHING_TO_PARSE_MSG.fullmatch(fail["progress_msg"])):
                raise BoundaryError("plan_record")
            return []
        if len(self.inserts) != 1 or self.doc_updates or self.begun != 1:
            raise BoundaryError("plan_record")
        rows = self.inserts[0]
        if len(rows) > MAX_RANGES:
            raise BoundaryError("range_limit")
        # No reuse: every row is unfinished, seeded and queued once, in order.
        if [m["id"] for _, m in self.messages] != [r["id"] for r in rows]:
            raise BoundaryError("plan_record")
        if not rows or self.redis != [("delete", self.aborted_key), ("set", self.pending_key, str(len(rows)))]:
            raise BoundaryError("plan_record")
        ranges = []
        for row in rows:
            # The fork stamps every row from get_vision_state: another value means the adapter was bypassed.
            stamp = row.get("vision_generation")
            if type(stamp) is not int or stamp != self.request["vision_generation"]:
                raise BoundaryError("plan_record")
            start, end, digest = row.get("from_page"), row.get("to_page"), row.get("digest")
            if (type(start) is not int or type(end) is not int or start < 0 or end <= start
                    or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{16}", digest)):
                raise BoundaryError("plan_range")
            ranges.append({"from_page": start, "to_page": end, "digest": digest})
        return ranges

    def queue_suffix(self):
        # task_service.py:671, the same expression; reported even when nothing
        # was queued. Queued messages must agree with it.
        suffix = "common" if self.request["doc"]["parser_id"] != "resume" else "resume"
        expected = self.fork["settings"].get_svr_queue_name(PRIORITY, suffix)
        if any(queue != expected for queue, _ in self.messages):
            raise BoundaryError("queue_name")
        return suffix


def _label(value):
    return value if isinstance(value, str) and _LABEL.fullmatch(value) and value.strip() == value else "invalid"


def effective_vision_config(doc_config, kb_config, vision_keys, defaulted_keys):
    """task_executor._effective_vision_parser_config (task_executor.py:439-480) on the
    document and dataset configs, without its logging; pinned equal to it in the lab tests.
    The dataset value of every dataset-owned vision key wins, except that an explicit
    document opt-out (enable_vision_rag false) wins over the dataset toggle. A
    `defaulted_keys` key (VISION_DATASET_DEFAULTED_KEYS, RC-269) the dataset leaves None or
    unset mirrors the dataset exactly (None stays None, unset stays unset) when the dataset
    config is non-empty; an empty dataset config keeps the document's value."""
    config = copy.deepcopy(doc_config or {})
    kb_config = kb_config or {}
    optout = (doc_config or {}).get("enable_vision_rag") is False
    for key in vision_keys:
        if kb_config.get(key) is not None:
            config[key] = kb_config[key]
        elif kb_config and key in defaulted_keys:
            config.pop(key, None)
            if key in kb_config:
                config[key] = None
    if optout:
        config["enable_vision_rag"] = False
    return config


def vision_admission(request, fork):
    """The vision stage's verdict: (refusals, settings). settings is None when the
    document does not run the vision step or when any refusal names a reason.

    The step runs as index mode decides (task_handler.py:1027-1033, task_executor.py:3260):
    the effective config's enable_vision_rag and _supports_vision_sidecar_indexing
    (task_executor.py:1062-1079), whose inline expression is a PDF or VISUAL type, or the
    effective vision_adaptive_scope for any other type (region-only vision; without the flag
    such a document runs text-only, with no vision refusal). Admitted: a model@instance@provider
    vision_retrieval_id, with sparse mode off or sentence_transformers + SPLADE_MODEL. Adaptive
    scope on a PDF changes no unit: the fork's page skip (task_executor.py:1368) intersects with the
    native pages. Quantization needs no check: the fork maps every value to none, int8 or binary. The
    returned settings are the four values the gateway records per dataset; the sparse model id is
    "" while sparse is off, because then it changes neither schema nor vectors."""
    vision_rag = fork["vision_rag"]
    file_type = fork["task_service"].FileType
    doc = request["doc"]
    config = effective_vision_config(doc["parser_config"], request["kb_parser_config"], vision_rag.VISION_PARSER_CONFIG_KEYS,
                                     vision_rag.VISION_DATASET_DEFAULTED_KEYS)
    supported = doc["type"] in {file_type.PDF.value, file_type.VISUAL.value} or vision_rag.vision_adaptive_scope(config)
    if not (vision_rag.is_vision_enabled(config) and supported):
        return [], None
    refused = []
    ref = config.get("vision_retrieval_id")
    if not ref:
        # The legacy resolver is reached through tenant_vision_retrieval_id alone.
        refused.append("vision:legacy_model" if config.get("tenant_vision_retrieval_id") else "vision:model_ref")
    elif not isinstance(ref, str) or ref.count("@") < 2:
        refused.append("vision:legacy_model")
    mode = vision_rag.vision_sparse_mode(config)
    sparse_model = vision_rag.vision_sparse_model_id(config)
    if mode not in ("off", "sentence_transformers"):
        refused.append("vision:sparse_mode")
    elif mode == "sentence_transformers" and sparse_model != SPLADE_MODEL:
        refused.append("vision:sparse_model")
    if refused:
        return refused, None
    return [], {"vision_quantization": vision_rag.vision_quantization(config), "vision_sparse_mode": mode,
                "vision_sparse_model_id": "" if mode == "off" else sparse_model, "vision_retrieval_id": ref}


def admission(request, fork):
    """Stages this document needs that the lab does not run yet, in a fixed order, and
    the vision settings of an admitted vision document (None otherwise).

    Each predicate is the fork's own function or its exact inline expression.
    """
    doc = copy.deepcopy(request["doc"])
    pc = doc["parser_config"]
    kb = copy.deepcopy(request["kb_parser_config"])
    refused = []

    # Observed pairs (canonical.py read_request): naive/general PDF with a local layout parser, or a
    # naive/general EPUB with any layout (naive.chunk's EPUB branch never reads it).
    layout = pc.get("layout_recognize", "DeepDOC")
    pdf = doc["type"] == fork["task_service"].FileType.PDF.value and doc["name"].lower().endswith(".pdf")
    epub = is_epub(doc["parser_id"], doc["type"], doc["name"])
    if not (doc["parser_id"] in {"naive", "general"} and isinstance(layout, str)
            and layout in LOCAL_LAYOUT_PARSERS and pdf) and not epub:
        refused.append(f"parser:{doc['parser_id']}/{_label(layout)}")

    # Vision is admitted for the scope in vision_admission; any other vision shape refuses by name.
    vision_refused, vision_settings = vision_admission(request, fork)
    refused.extend(vision_refused)

    # TOC (task_handler.py:1003) is admitted: index mode builds the TOC chunk of each range and the
    # gateway admits it. toc_extraction also maximises the task page size (task_service.py:642), which
    # queue_tasks applies itself; the plan result carries the exact per-document flag (toc_requested).

    # chunk_post_processor.py:1254-1255: inline RAPTOR runs only on parser_config.raptor.do_raptor.
    # use_raptor is not a parse-time gate. A non-dict truthy value would raise there: fail closed.
    raptor = (pc or {}).get("raptor") or {}
    if not isinstance(raptor, dict) or raptor.get("do_raptor"):
        refused.append("raptor")

    # chunk_post_processor.py:1127-1128 (run_document_structure_compile): work exists when the
    # template groups resolve to templates (chunk_post_processor.py:477-489). Resolution needs
    # the database; any configured group id is refused.
    if fork["chunk_post_processor"]._parser_config_compilation_template_group_ids(pc):
        refused.append("structure_compile")

    # document_service.py:1806: the settle-time per-document enrichment task is not refused; Go runs it as the
    # enrichment follow-up row (enrich mode, CANONICAL.md). Whether it runs gates the two refusals below.
    vision_rag = fork["vision_rag"]
    enrichment = vision_rag.is_artifact_enrichment_enabled_for_doc(pc, kb)

    # The residual-VLM lane (task_handler.py:760-763) resolves the dataset's artifact_enrichment_vlm_model; the lab
    # resolves it as a tenant_model id (design Q6). Any other string the fork stores is refused by name, only while
    # the lane would run: a document whose enrichment is off parses, as in the fork.
    model = vision_rag.artifact_enrichment_vlm_model_for_doc(pc, kb)
    if enrichment and model and not _TENANT_MODEL_ID.fullmatch(model):
        refused.append(REFUSAL_VLM_MODEL)

    # task_handler.py:865-867: the P3 heading-prefix re-embed (a full upsert of existing canonical ids with changed
    # vectors) runs inside the enrichment task, which the fork queues only while enrichment is enabled
    # (document_service.py:1806); the gateway does not admit it.
    if enrichment and vision_rag.is_artifact_heading_prefix_enabled_for_doc(pc, kb):
        refused.append("artifact_heading_prefix")

    # The dataset's visual-graph build (DocumentService._maybe_queue_visual_graph) is not refused: Go's sweep runs
    # it per dataset in VG mode, so visual_graph_enabled never gates a document's parse.

    # chunk_service.py:200-217, through the shared gates (llm_extras). Keywords, questions and metadata are admitted:
    # parse mode carries the chat model of the effective id (extras_verdict). Tag sets search other datasets and draw
    # their prompt with random.choices: refused. An extras document whose effective id the verdict cannot carry is
    # refused by name (the fork's resolver fails on it too).
    extras = llm_extras(pc, kb)
    if extras.tags:
        refused.append("tag_kb")
    if extras.needs_chat and unusable_chat_llm_id(chat_llm_id(pc, request["chunking_config"].get("llm_id"))):
        refused.append("chat_llm_id")

    # Figure description (a DeepDOC parse with a tenant VISION default) is admitted: parse mode carries the
    # tenant's image model as Go resolved it; the result carries the per-document flag (figure_verdict).

    # The effective chunker config (chunk_builder.py:91-99): table merge, OCR merge, then
    # dataset Element grouping, which clears the child delimiter for PDFs. A non-empty
    # effective children_delimiter makes naive.py:1166 emit mom rows
    # (rag/nlp/__init__.py:1003-1009); same test as artifact_enrichment.py:104.
    task = {"parser_id": doc["parser_id"], "parser_config": pc, "kb_parser_config": kb, "name": doc["name"]}
    effective = fork["table_es_metadata"].merge_table_parser_config_from_kb(task)
    effective = fork["ocr_config"].merge_ocr_parser_config_from_kb(task, parser_config=effective)
    effective = fork["element_grouping"].grouping_effective_parser_config(effective, kb, doc["name"])
    if str(effective.get("children_delimiter") or "") != "":
        refused.append("parent_chunks")
    return refused, vision_settings


def enrichment_verdict(request, fork):
    """The fork's artifact-enrichment verdict for the document, from its own functions on the RAW document and
    dataset configs (vision_rag.py; the effective-vision merge would let the dataset clobber a document opt-out).
    vision_for_doc is the raw is_vision_enabled_for_doc the fork's vision group writer gates on
    (task_handler.py:797), not the plan's vision flag, which also needs a type the sidecar renders."""
    vision_rag = fork["vision_rag"]
    pc = request["doc"]["parser_config"]
    kb = request["kb_parser_config"]
    return {"enabled": vision_rag.is_artifact_enrichment_enabled_for_doc(pc, kb),
            "expected_version": vision_rag.expected_artifact_enrichment_version(pc, kb),
            "vlm_model": vision_rag.artifact_enrichment_vlm_model_for_doc(pc, kb),
            "vision_for_doc": vision_rag.is_vision_enabled_for_doc(pc, kb)}


def figure_verdict(request):
    """describes_figures on the plan records: the document row and the tenant's img2txt_id the chunking config
    carries (the fork's task takes the same Tenant.img2txt_id)."""
    doc = request["doc"]
    return describes_figures(doc["parser_id"], doc["type"], doc["name"], doc["parser_config"],
                             request["chunking_config"].get("img2txt_id"))


def extras_verdict(request):
    """llm_extras and chat_llm_id on the plan records: whether the document runs an extra that calls the chat model,
    and the effective id as a verdict carries it (the tenant's llm_id is the chunking config's, which the fork's task
    takes from the same Tenant.llm_id)."""
    pc = request["doc"]["parser_config"]
    return (llm_extras(pc, request["kb_parser_config"]).needs_chat,
            verdict_chat_llm_id(chat_llm_id(pc, request["chunking_config"].get("llm_id"))))


def plan(request, binary):
    """Run the fork's queue_tasks once and return its split and the admission verdict."""
    from canonical_bootstrap import load_plan_modules
    fork = load_plan_modules()
    recorder = PlanRecorder(request, binary, fork)
    recorder.install()
    fork["task_service"].queue_tasks(copy.deepcopy(request["doc"]), SOURCE_BUCKET, request["source"]["name"], PRIORITY)
    refused, vision_settings = admission(request, fork)
    extras, chat_id = extras_verdict(request)
    return {"ranges": recorder.ranges(), "refused": refused, "queue_suffix": recorder.queue_suffix(),
            "vision": vision_settings is not None, "vision_settings": vision_settings,
            "toc": toc_requested(request["doc"]), "enrichment": enrichment_verdict(request, fork),
            "figure_description": figure_verdict(request), "llm_extras": extras, "chat_llm_id": chat_id}


def _enrichment_shape(verdict, refused):
    if not (isinstance(verdict, dict) and set(verdict) == set(ENRICHMENT_FIELDS) and len(verdict) == len(ENRICHMENT_FIELDS)
            and type(verdict["enabled"]) is bool and type(verdict["vision_for_doc"]) is bool
            and isinstance(verdict["expected_version"], str) and _ENRICHMENT_VERSION.fullmatch(verdict["expected_version"]) is not None
            and isinstance(verdict["vlm_model"], str) and _VLM_MODEL_TEXT.fullmatch(verdict["vlm_model"]) is not None
            and verdict["vlm_model"].strip() == verdict["vlm_model"]):
        return False
    model = verdict["vlm_model"]
    return not (verdict["enabled"] and model and not _TENANT_MODEL_ID.fullmatch(model)) or REFUSAL_VLM_MODEL in refused


def serialize_plan_result(request, outcome):
    result = {key: request[key] for key in ("schema", "request_id", "scope", "profile")}
    result.update(ranges=outcome["ranges"], refused=outcome["refused"], queue_suffix=outcome["queue_suffix"],
                  vision=outcome["vision"], vision_settings=outcome["vision_settings"], toc=outcome.get("toc"),
                  enrichment=outcome.get("enrichment"), figure_description=outcome.get("figure_description"),
                  llm_extras=outcome.get("llm_extras"), chat_llm_id=outcome.get("chat_llm_id"))
    settings = result["vision_settings"]
    if (result["queue_suffix"] not in ("common", "resume") or len(set(result["refused"])) != len(result["refused"])
            or type(result["vision"]) is not bool or result["vision"] != (settings is not None)
            or type(result["toc"]) is not bool or type(result["figure_description"]) is not bool
            or type(result["llm_extras"]) is not bool or not isinstance(result["chat_llm_id"], str)
            or len(result["chat_llm_id"]) > MAX_CHAT_REF
            or (settings is not None and (set(settings) != set(VISION_SETTING_KEYS)
                                          or any(not isinstance(v, str) for v in settings.values())))
            or not _enrichment_shape(result["enrichment"], result["refused"])):
        raise BoundaryError("plan_result")
    finite_tree(result)
    encoded = json.dumps(result, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
    if len(encoded) > MAX_OUTPUT:
        raise BoundaryError("output_limit")
    return encoded + b"\n"
