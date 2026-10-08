# Review — Gate F plan v1 (fork settings through the Go API), 2026-10-08

Reviewer: codex gpt-6.1-sol (profile: default), findings verified and extended in-model.
Scope: `gate_f_plan_v1.md` at 2fec42b31 (spike/go-qdrant-rc1), against `fork_settings_map.md`, the vendored fork
(`vision_sidecar/vendor`, "V:"), the Go tree ("go:"), `go_lab_rebase_prompt.md` and AGENTS.md. Read-only; no model
call, no container started; read-only `docker exec ragflow_test` for package versions and two env names only.
The Codex output file also contained an unrelated second review of `gate_q1_plan_v2.md`; it was discarded.

Status: VERIFIED = the cited code was read and says what the finding claims; SUSPECTED = reachability or a library
behaviour not confirmed.

## Findings

### High

**F1 (High) — top-level `ext` mirrored as written lets a client set any knowledgebase column (fork-defect candidate F-SET-8).**
Plan F4 create: "top-level `ext` accepted"; F4 update: "ext/metadata pops" (the re-merge is not mentioned).
Evidence: `CreateDatasetReq.ext: dict` is untyped (V:api/utils/validation_utils.py:768); create does
`req.update(ext_fields)` and passes `**req` into `create_with_name`, whose payload is `{id, name, tenant_id,
created_by, parser_id, **kwargs}` (V:api/apps/services/dataset_api_service.py:348-351,
V:api/db/services/knowledgebase_service.py:490-497), so `ext: {"created_by": …, "chunk_num": …, "status": …,
"parser_config": {…}}` overrides columns and replaces the validated `parser_config` unvalidated. Update does the same
(`req.update(ext_fields)`, :607) and writes `req` through `KnowledgebaseService.update_by_id` (:794), so
`PUT {"ext": {"tenant_id": "<other>"}}` moves a dataset, and `{"ext": {"chunk_num": 0}}` followed by a second PUT
defeats the vision-flip guard (:632-637). (Unknown keys most likely raise in peewee `Model.update` and surface as
102 "Internal server error": SUSPECTED, library behaviour not executed.)
Failure in the lab: Go is the single mutation applier and owns the counters (L16/L19); a verbatim port lets the REST
API write `chunk_num`/`doc_num`/`tenant_id` and bypass F1's validation for the whole config.
Fix: define top-level `ext` for fork datasets as a closed set (keys that are `CreateDatasetReq`/`UpdateDatasetReq`
fields, re-validated by the worker after the merge; anything else refused with a named 101), keep the fork's
position and precedence for those keys (Codex: the re-merge happens before `ensure_tenant_model_id_for_params` on
both paths), record the deviation under L1, and report F-SET-8 to production. VERIFIED.

**F2 (High) — the plan creates delta rows and keeps live inheritance for existing data, while the runner replaces.**
Plan F3: "Existing lab documents without a row keep today's behaviour (profile config)"; F4 PATCH "merges into that
row"; F5 propagation and ingest `apply_kb` write "the document row". Evidence: the runner uses the row instead of
the profile when one exists (go:internal/ingestion/forkrun/runner.go:225-233). For a rowless document, a PATCH, a
propagation or an `apply_kb` that creates a row from the submitted/changed keys only produces a delta row, and the
next run silently drops every dataset key (D-SET-1 again). Separately (Codex), a rowless document inherits every
later dataset edit (`layout_recognize`, `chunk_token_num`, TOC) while documents uploaded after Gate F keep a
snapshot: two semantics in one dataset; the fork is snapshot-only (V:api/db/services/file_service.py:658-669).
Existing profiles were created `{}` (go:internal/service/dataset/crud.go:203-215) and acceptance filled some by SQL:
a PUT merges onto that with no create-time defaults, so such datasets never get the fork's `get_parser_config`
defaults (including the env-driven sparse defaults, F12).
Fix: a one-time, logged materialisation step before settings writes are enabled: (a) each fork profile stores
`get_parser_config(kb.parser_id, stored)` (the ported function); (b) each rowless document of a fork dataset gets a
full snapshot row of its current effective config, under the dataset rule of F17; plus the rule that any writer
that finds no row first materialises the full snapshot, never a delta. Pin: a PATCH/propagation/`apply_kb` on a
rowless document keeps every dataset key. VERIFIED.

**F3 (High) — "under the tenant lock" blocks the API for up to three hours and does not fence whole runs.**
Plan F5. Evidence: the only lock that guards vision collection writes is the Kvrocks lease
`forkindex_<collection>`, taken per index call with a wait of `forkrun.IndexBudget` = 3 h 1 min
(go:internal/ingestion/service/fork_document.go:103-110, go:internal/ingestion/forkrun/sidecar.go:43,163-167).
A PUT taking it waits behind any in-flight vision range. The runner reads
both configs once per run, before planning (runner.go:225-262), and every range carries those settings; the lock is
released between ranges (Codex), so a sparse/quantization rewrite between two ranges makes the run's next range fail
`VisionSettingsMismatch` after earlier ranges wrote output (sidecar.go:344-357, 359-378). L26's order is run lease,
then runtime lease, then collection lock (go_lab_rebase_prompt.md:842-850); a settings write that also takes run
leases must keep that order.
Fix: specify the fence: a bounded try-acquire (seconds) of the collection lock with a named 102 refusal on
contention, and either refuse vision-setting changes while any document of the dataset holds a run lease or is
RUNNING (recorded deviation; the fork does not refuse) or accept and document that in-flight runs fail named on
their next range. Test both contention cases. VERIFIED.

**F4 (High) — `vision_settings` reconciliation covers sparse and quantization only.**
Plan F5. Evidence: the record holds four keys including `vision_retrieval_id`, compared exactly
(go:internal/ingestion/forkrun/sidecar.go:323-357; `VISION_SETTING_KEYS` in vision_sidecar/canonical_plan.py:36).
The fork's model-change guard compares only the part before the first `@` (V:dataset_api_service.py:639-650), so
`m@inst1@prov` to `m@inst2@prov` is allowed with chunks, and the lab's next range fails. With `chunk_num == 0` the
fork allows any flip or model change, but a document purge keeps the collection and the record
(go:internal/ingestion/forkrun/purge.go:111-129 deletes points only; the collection is dropped only on dataset
delete), so after "delete all documents, change the model" every vision range fails against the old record (Codex).
Fix: one rule for all four keys: on any allowed change of a recorded effective key, either rewrite the record (same
model, instance-only change; quantization; sparse after the wipe) or, when the collection is empty and the schema
changes (model), drop the per-dataset collection and clear the record under the lock; refuse otherwise. VERIFIED.

**F5 (High) — the fork's update applies irreversible vision effects before checks that can still refuse.**
Evidence: in `update_dataset` the sparse wipe and quantization (V:dataset_api_service.py:652-731) run before the
chunk-method rule (:735), the vision re-verify (:754-760), name uniqueness (:762-765), embedding availability
(:767-778), pagerank (:779-792) and the write (:794). Mirrored in the plan's order (F4 update list) together with
F5's `vision_settings` rewrite, a later refusal (for example a duplicate name) leaves vectors wiped or re-quantised
and the record rewritten while the stored config keeps the old values: every later vision range then fails. The plan
also leaves in-place failures open: the fork logs and continues (:678-683, :710-715), while
`DeleteSparseVectorsByDataset` can stop part-way (go:internal/engine/qdrant/storage.go:389-409) and
`SetVisionQuantization` returns `ErrScope` for a missing collection (go:internal/engine/qdrant/vision.go:163-176).
Fix: run every refusal first, then the store calls, then config and record in one DB transaction, all under the F3
fence; on a store failure refuse with a named 102 and leave config and record unchanged; a missing legacy collection
is not a failure. Record the reordering as a lab deviation and the fork's order as fork-defect candidate F-SET-9.
VERIFIED.

**F6 (High) — "reset to UNSTART (existing Go reset path)" is not what the Go reset does.**
Evidence (Codex, re-read): `resetDocumentForReparse` sets `progress = 0` and parser/pipeline only, and releases
counters only when `doc.TokenNum > 0` (go:internal/service/document/document_parse.go:443-475); the status a PATCH
reports is derived from the ingestion task, which the reset leaves terminal
(go:internal/service/document/document_dataset_update.go:579-589). The fork sets `run = UNSTART`, clears
`progress_msg` and releases counters independently of tokens (V:api/apps/services/document_api_service.py:133-159).
The fork purger releases no counters (purge.go:111-129).
Failure: an `ocr_override` change purges the output but the document still reports its old terminal status and
message; a document with chunks and zero tokens keeps a non-zero dataset `chunk_num`, which then blocks F5's vision
guards (zero-token reachability: SUSPECTED).
Fix: specify the fork-branch reset in Go terms (task state superseded or cleared, `progress_msg` cleared, counters
released by the guarded transaction regardless of tokens) and pin each part. VERIFIED (code), SUSPECTED (reach).

### Medium

**F7 (Medium) — error codes and step order differ by route; the plan's worker returns "code 101" for every kind.**
Evidence: document PATCH checks `name: null`, dataset ownership and document ownership before validation and returns
validation errors as 102 `DATA_ERROR` (V:api/apps/restful_apis/document_api.py:277-297; `RetCode` 101/102 at
V:common/constants.py:49-50). Dataset create maps service `LookupError`/`ValueError` to 101 and other exceptions to
102 "Internal server error"; update maps `OperationalError` to "Database operation failed"
(V:api/apps/restful_apis/dataset_api.py:148-166, 302-317). The map's §1.8 "error code split 101/102" is therefore
route-specific. Fix: the worker returns the message; the Go handler assigns the code and keeps each route's order;
golden cases per route. VERIFIED.

**F8 (Medium) — update validation needs the path id injected and removed.**
Evidence (Codex): `UpdateDatasetReq.dataset_id` is required (V:validation_utils.py:1053-1066); the route passes
`extras={"dataset_id": dataset_id}` and the helper strips extras after the dump (dataset_api.py:301-302,
validation_utils.py:110-120). A worker given the body alone fails every PUT with "Field required". Fix: the request
carries the path id as an extra; the worker merges it, validates and strips it. VERIFIED.

**F9 (Medium) — the worker contract is a dump, but the fork's PATCH stores the raw body and reads model attributes; and
JSON numbers must reach Python unchanged.**
Evidence: create dumps with `exclude_unset=False`, update with `True` (validation_utils.py:46-47,115;
dataset_api.py:148,302); document PATCH dumps nothing: it merges the raw `req["parser_config"]` plus
`update_doc_req.parser_config.ext` and reads `chunk_method`, `pipeline_id`, `parser_config_reset_keys` and
`meta_fields` from the model (document_api.py:295-372). The fork validates Python objects from `json.loads` in strict
mode (validation_utils.py:107-113), so `8.0` for an int fails; if Go builds the payload from a decoded
`map[string]any` (float64), `8.0` is re-encoded as `8` and passes, which breaks "strict-type parity by construction".
The Go handlers already hold the raw bytes (go:internal/handler/dataset.go:237-256).
Fix: per-kind response (`dataset_create`: full dump; `dataset_update`: unset-excluded dump; `document_update`: ok
plus the validated attributes), payload = the original body bytes (plus extras), a golden case with `8.0` and `true`
for int fields. Port the transport messages of `validate_and_parse_json_request` (content type, malformed JSON,
non-object payload; validation_utils.py:96-106) in Go. VERIFIED.

**F10 (Medium) — the ports list misses fork steps that live in `document_api.py`, and DB-dependent checks.**
Missing: `_normalize_legacy_raptor_config`, run on the raw body BEFORE validation (document_api.py:105-131, 275;
Codex: a legacy `raptor.threshold` PATCH passes in the fork and fails strict validation otherwise);
`_normalize_parser_config_compilation_template_group_ids` and `_compilation_template_group_id_changed`
(document_api.py:132-155, 346-347, via `chunk_post_processor._parser_config_compilation_template_group_ids`); the
reparse decision itself (`pipeline_id` present resets even when unchanged; in the `chunk_method` branch the
ocr/template reset fires only when the method is unchanged; :355-372); `validate_document_update_fields` (immutable
`chunk_count`/`token_count`/`progress`, name uniqueness, chunk method vs file type;
document_api_service.py:214-248; the plan's worker request carries no document row);
`trigger_enrichment_backfill_on_config_change` (document_api.py:353; artifact enrichment is refused by admission:
state no-op or refusal). `VISION_PARSER_CONFIG_KEYS` has 19 keys, not 18 (V:rag/utils/vision_rag.py:283-313; map
and plan both say 18): take the set from the vendored source in the golden, never a hand-written list.
Fix: add these to F2 and the corpus. VERIFIED.

**F11 (Medium) — the golden generator cannot import the vendored service modules "under the inert-config ORM guards".**
Evidence: `dataset_api_service`, `document_api_service` and `document_api` live under `api.apps`, whose package
`__init__` runs `settings.init_settings()` and reads the Redis config and secret key at import
(V:api/apps/__init__.py:41, 87-89); Q1's inventory measured that `import api.apps` needs a reachable Qdrant and
`minio.host` (gate_q1_plan_v2.md:13-14). The ORM guard exists (vision_sidecar/canonical_bootstrap.py:221-271) but
does not cover that init. `api/utils/api_utils.py` and `tenant_utils.py` import the DB layer and services.
Fix: decide now for source extraction by `ast` from the hash-pinned vendored files (as map §4.4 did), with a test
that fails when an extracted function's source changes; import only `validation_utils`, `rag/utils/ocr_config.py` and
`rag/utils/vision_rag.py`, whose imports are light. VERIFIED.

**F12 (Medium) — create-time sparse defaults come from env that the lab does not set.**
Evidence: `get_parser_config` reads `VISION_SPARSE_MODE`/`VISION_SPARSE_MODEL` (V:api/utils/api_utils.py:454-455);
production runs with `sentence_transformers` / `naver/splade-v3-distilbert` (read-only `env` in `ragflow_test`);
neither name appears in `docker/compose.go-app.yml` or `/home/jo/rf/config_go/service_conf.go-lab.yaml`. A Go port
reading process env yields `off`/null, so lab-created vision datasets differ from production's defaults, and the
golden is ambiguous about the env it ran under. Fix: a named lab setting with production's two values, the golden
generated with them, and a pin. VERIFIED.

**F13 (Medium) — "the fork's rewrite rules … using Go's model resolver" cannot both hold.**
Evidence: `_verify_vision_retrieval_selection` resolves by tenant-model id, then by legacy name, keeps a UUID as the
stored ref and rewrites legacy names to `name@factory` (dataset_api_service.py:237-283); its failure message embeds
the Python exception text. The lab's `VisionModelResolver` refuses anything with fewer than two `@`
(go:internal/ingestion/forkrun/visionmodel.go:53-57), and admission refuses such a ref as `vision:legacy_model`
(vision_sidecar/canonical_plan.py:333-338). A UUID or legacy name the fork accepts would be saved and then refused at
run time. Fix: refuse at write time any ref the lab cannot run (named message, recorded deviation), port the
provider-instance branch exactly, and state that the `{exc}` part of the message is not reproduced. VERIFIED.

**F14 (Medium) — document settings readback and response projections are missing.**
Evidence (Codex, re-read): document list, PATCH response and upload response return `document.parser_config`
(go:internal/handler/document.go:1252; go:internal/service/document/document_dataset_update.go:602;
go:internal/service/document/document_upload.go:368); the fork returns the stored document config
(document_api.py:930-937). After Gate F a PATCH of `ocr_override` succeeds while its response and the list show the
old component-scoped config, and the chunk-method dialog hydrates from that. Fix: fork projections for document
list/detail, PATCH and upload responses (with the fork's metadata-schema conversion) and round-trip tests. VERIFIED.

**F15 (Medium) — the GET change breaks the lab's current Go settings UI on every qdrant dataset until the frontend gate.**
Plan F4 GET puts the fork config into `parser_config`. Every qdrant dataset is fork-profile (crud.go:203-215); the Go
UI variant hydrates and saves component-scoped `parser_config` (map §3.5), so its next save sends `Parser:…` keys
that `ParserConfig` (`extra="forbid"`) rejects, and even a rename from that page fails. Fix: deliver the fork config
in a separate key until the frontend gate (map C6 option), or record the interim UI breakage and its end condition.
VERIFIED (code), SUSPECTED (exact UI save body not exercised).

**F16 (Medium) — the snapshot must be taken at every document insert, from the fork config.**
Evidence: `InsertDocument` is the single insert transaction (go:internal/service/document/document_crud.go:385-406)
with five callers: local, empty and web upload (document_upload.go:98, 148, 291), file-manager link
(file2document.go:250) and the syncer (sync_document.go:122). The plan says "at upload". The current source of the
document config is `kb.ParserConfig` (component-scoped, document_upload.go:45-50). Fix: write the
`fork_document_config` row inside `InsertDocument` for fork datasets, from `fork_dataset_profile.parser_config` plus
the allow-listed `table_column_*` override (go:internal/handler/document.go:1043 matches the fork's list,
document_api.py:749-751), for all five callers. VERIFIED.

**F17 (Medium) — config writes have no concurrency rule; the L18 amendment drops the one the map lists.**
Evidence: map §6.2 asks for "a lock/transaction rule for config writes versus uploads and runs"; the plan's
Invariants paragraph omits it. Two concurrent PUTs each deep-merge from the row they read and the last one wins; an
upload's snapshot can read a half-applied update (the fork has the same races, unguarded). Fix: read the profile row
`FOR UPDATE` and write it in the merge transaction; the upload snapshot reads the profile inside the insert
transaction; state it in L18. VERIFIED (absence in the plan).

**F18 (Medium) — Go `apply_kb` is accepted and ignored today; the map says it merges.**
Evidence (Codex, re-read): `ApplyKB` is passed into `StartParseDocuments`
(go:internal/service/document/document_ingest.go:113), which never reads it (document_parse.go:81-108); map §3.2
says it "merges KB llm/metadata into the document row". Fix: correct the map; implement and test the fork's write
(`llm_id`, `enable_metadata`, `metadata` from the profile config into the full document row, F2). VERIFIED.

**F19 (Medium) — the fork's PATCH writes the config before the reset can refuse.**
Evidence: `DocumentService.update_parser_config` runs (document_api.py:349) before `reset_document_for_reparse`,
which refuses an active parse (document_api_service.py:124-131); the merged config stays and the 102 is returned. A
retry of the same PATCH then sees no `ocr_override` change and never resets. Fix: decide (in the lab, refuse before
writing: recorded deviation and fork-defect candidate F-SET-10; or mirror and document). VERIFIED.

### Low

**F20 (Low) — custom pipeline on fork datasets.** L19 refuses a fork-profile document with a `pipeline_id` at run
time (go_lab_rebase_prompt.md:466-473); the plan's create/update/PATCH accept `pipeline_id`/`parse_type` as the fork
does. Refuse at write time with a named message for fork datasets, or state that it is saved and refused at run.

**F21 (Low) — F-SET-1 wording.** `update_chunk_method` merges the method defaults (`dfs_update` overwrites the keys
the defaults carry, merges nested dicts and keeps the rest; V:api/db/services/document_service.py:1409-1429). The
plan's "overwrites the stored config with method defaults" reads as replacement (Codex); the consequences the
operator question names (vision off, Docling to DeepDOC) still hold. Reword.

**F22 (Low) — `graphrag_effective_limits` is in the GET list but not in the ports.** It is computed from the owner
tenant's model configuration (V:dataset_api_service.py:101, 533). Port it (named) or omit it with a reason.

**F23 (Low) — test tiers are not named.** The Go golden-equality test is unit; Go tests that start the validator
worker need the Python runtime and are `integration`; route tests against MySQL are `integration`; acceptance 4 is
`e2e`/`manual` (AGENTS.md "Go Test Tiers"). Acceptance 4's TOC step must use the L28 chat stub (no cloud model):
say so.

**F24 (Low) — create branch criterion and availability.** At create no profile row exists; the fork branch is decided
by `doc_engine == qdrant` (crud.go:203-215), so every lab dataset create depends on the validator worker. State the
criterion and the named refusal while the worker is starting or down.

**F25 (Low) — record the version pin.** "Parity by construction" depends on the runtime: pydantic 2.12.5,
pydantic_core 2.41.5 and quart 0.20.0 match between `.runtime/vision/site-packages` and `ragflow_test` (checked here;
this closes map §5.4's open comparison). Add a sidecar test that asserts these versions.

## Verified clean
- `validation_utils.py` is importable standalone: stdlib, pydantic, pydantic_core, `quart.Request`, werkzeug,
  `api.constants` (no imports), `api.db/__init__` (enum + `common.constants`), `api.utils/__init__` (`importlib`),
  `api.utils.pagination_utils` (no imports), `common.constants` (stdlib); `api/__init__.py` holds only a comment.
  Quart and werkzeug are in the lab runtime; versions match production (F25).
- The API service already has the sidecar and lab-Python mounts (shared `x-app` anchor, docker/compose.go-app.yml),
  so a validator child of the API process needs no new mount.
- `InsertDocument` is a joinable transaction (F16 says where to use it); document, dataset and user delete already
  remove the fork rows (L18).
- The upload override allow-list (`table_column_mode`, `table_column_roles`) matches the fork.
- `llm_extras` admission follows the fork's gate (214e36c71, 7beb8ed95 exist; canonical.py `metadata_extraction_enabled`).
- The plan's anchors `dataset_api_service.py:564-813` (update) and `runner.go:229-233` (replace) are correct; the
  fork's propagation rule (changed keys only, `chunk_num == 0` and `progress <= 0`, warning on an overwritten opt-out)
  is described correctly (V:dataset_api_service.py:166-234).
- The L18 amendment (marker immutable, config writable) is consistent with L18's current text; L29 (Q1 v2) and L30
  (this plan) do not collide, but neither has landed: keep the order Q1-b before F-b.
- The vision guards' counter exists: a run's absolute counts roll their delta into `knowledgebase.chunk_num` in one
  transaction (go:internal/service/document/document_crud.go:164-199). Not checked: whether Go writes
  `document.progress` with the fork's convention (0 not started, >0 running, 1 done, <0 failed) for fork runs; the
  propagation predicate (`progress <= 0`) depends on it, so v2 should state and pin it.
- The new Python worker mode and golden generator fall under the AGENTS.md fork-specific exception for
  `vision_sidecar/` ("settings semantics").

## Tests touched
None (plan review). No test was run.

## Verdict
**DO NOT SHIP** v1; a v2 is needed before slice F-a. Findings that require a design decision in the plan, not only
wording: F1 (top-level `ext` closed set), F2 (materialisation of existing profiles and rowless documents; no delta
rows), F3 (fence and lock wait), F4 (record reconciliation for all four keys), F5 (refusals before irreversible
effects, failure handling), F6 (what the reset means in Go's task-derived status model). F7-F19 are contract and
completeness fixes v2 should carry; F20-F25 are small.
