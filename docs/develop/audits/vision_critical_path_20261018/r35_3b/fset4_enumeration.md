# 3b slice F-SET-4: embedding-model change guard (enumeration, 2026-10-28)

Enumeration only (first-shot rule: reviewed before any design or code). Sources: fork `/home/jo/rf/ragflow_p1` at
`5f8f78522` (read-only), main `2b9702da9`, lab probes (read-only, this session).

## 1. The fork's behaviour (target)

- **Guard** `api/apps/services/dataset_api_service.py:800-824` (`update_dataset`, inside `if "embd_id" in req`):
  1. falsy `embd_id` → `kb.embd_id`; `verify_embedding_availability(embd_id, tenant_id)` (requester's tenant) → refusal;
  2. `tenant_embd_id` = `embd_id` when `TenantModelService.get_by_id(embd_id)` finds it (an id given as the ref), else
     `resolve_model_id(tenant_id, EMBEDDING, embd_id)`;
  3. `model_changed = embd_id != kb.embd_id and str(tenant_embd_id) != str(kb.tenant_embd_id)` (**both** must differ);
  4. `if model_changed and kb.chunk_num` (the **counter**, not a live count): `check_embedding(dataset_id, tenant_id,
     {"embd_id": embd_id})` in a thread; any status but `True` refuses with
     `"Cannot change the embedding model of a dataset with {chunk_num} chunk(s): {reason} Re-parse the documents with
     the new model in a new dataset, or delete the documents first."`, `reason` = `result["message"]` for a dict
     (not_effective) else the string.
  5. Order: after the name-duplicate check and the embedding resolution, **before** the pagerank refusal and before
     every store step (`_apply_vision_store_changes`) and the row write ("Every refusal is above this line").
- **Wire** (`api/apps/restful_apis/dataset_api.py:315-321`): `(False, msg)` → `get_error_data_result(message=msg)` =
  HTTP 200, `{"code": 102, "message": msg}` (`RetCode.DATA_ERROR`, `api/utils/api_utils.py:410-416`).
- **check_embedding** `dataset_api_service.py:1797-2020`:
  - access: `KnowledgebaseService.accessible(dataset_id, tenant_id)` → "no authorization"; `get_by_id` → "Invalid
    Dataset ID"; `embd_id` required; `verify_embedding_availability`; model config
    `resolve_model_config(kb.tenant_id, EMBEDDING, embd_id)` → `LLMBundle(kb.tenant_id, …)` (owner's tenant).
  - sampler (`n = check_num`, default 5): `docStoreConn.search` on `ragflow_<kb.tenant_id>`, condition
    `{"kb_id", "available_int": 1}`, no match expressions, offset 0, limit 1 → total; `n = min(n, total)`;
    `offsets = sorted(random.sample(range(min(total, 1000)), n))`; per offset a search with
    `select_fields = (docnm_kwd, doc_id, content_with_weight, page_num_int, position_int, top_int)`, offset, limit 1 →
    id → `docStoreConn.get(cid, index, [kb_id])` → first key ending `_vec` (`q_<dim>_vec`) as the stored vector.
    Missing collection (`not_found`) → empty sample.
  - On Qdrant (`rag/utils/qdrant_conn.py:1471-1680`): no expressions → `_scroll_points` over the collection, filter
    `kb_id` + `must_not available_int < 1` (missing `available_int` counts as available, `:611-615`), hits in scroll
    order, `total` exact (`relation eq`). Each sampled offset re-scrolls the whole dataset. `get` (`:1300-1330`)
    returns the payload plus `q_<dim>_vec` from the `dense` vector.
  - per sample: `title = docnm_kwd or "Title"`; `txt_in = "\n".join(question_kwd) or content_with_weight`, table tags
    stripped (`_clean`); empty text → result `no_text`; no vector → `no_stored_vector` (both skipped, not refused);
    `v = emb_mdl.encode([title, txt_in])` (one call, passage encode); dimension mismatch → `AssertionError` caught →
    `(False, "Embedding failure. …")`; `sim = max(cos(v[1], stored), cos(0.1·v[0] + 0.9·v[1], stored))`;
    `match_mode` is the **last** sample's (`content_only` | `title+content`).
  - verdict: no valid sims → `(False, "No embedded chunks are available to compare.")`; `avg ≥ 0.9` → `(True, data)`;
    else `("not_effective", {code: RetCode.NOT_EFFECTIVE, message: "Embedding model switch failed: …below 0.9…",
    data})`. The route (`dataset_api.py:1462-1470`) answers code 0, `get_json_result(code=10, …, data)`, or 102.
- **Encoder for the lab's models.** `HuggingFaceEmbed` (`vendor/rag/llm/embedding_model.py:1344-1379`) uses
  `HuggingFaceRetrievalRuntimeClient` whenever the model is a known jina-v4 retrieval model with a base URL
  (`huggingface_retrieval_runtime.py:39-49`): `POST <root>/embed {"model", "inputs", "mode": "passage", "task":
  "retrieval"}`. Lab datasets: 24 `jinaai/jina-embeddings-v4@jina-runtime@HuggingFace`, 2 `…@default@HuggingFace`,
  1 stored as a tenant-model id (lab MySQL, read-only; 15 of 27 have `chunk_num > 0`). All are jina-v4.

## 2. Go today

- **Writer.** The only lab-reachable writer of `knowledgebase.embd_id`/`tenant_embd_id` on an existing row is
  `UpdateForkDataset` → `updateForkDatasetPass` (`internal/service/dataset/fork_routes.go:514-531`, applied at
  `:546-547` inside the row-lock transaction from `lockAccessibleDatasetForUpdate` `:406`), via `PUT
  /api/v1/datasets/:dataset_id` (`router.go:361` → `handler/dataset.go:426`, diverted by `ForkSettingsMode()` at
  `:442`). It checks availability (`:522`) and resolves `tenant_embd_id` with `ModelFactory.ResolveInfo` (`:525-528`);
  **no chunk guard**. A vision-setting change runs the pass twice (`fork_vision_settings.go:242-274`: first pass,
  then again under the tenant index lock).
- Other writers (explorer sweep, codegraph callers + grep): `service/dataset/update.go:262-283` (non-fork
  `UpdateDataset`; not reached on Qdrant); `dao/kb.go:135` `Update` (0 callers); `dao/model_migration.go:117` startup
  id normalisation / `tenant_embd_id` back-fill (once per DB version, not a model change); `forkquery/labdata`
  importer (manual test only). Creation (`crud.go:142-181`, `fork_routes.go:200-236`) has no chunks.
- **Check route.** `POST /api/v1/datasets/:dataset_id/embedding/check` (`router.go:363` → `handler/dataset.go:930`) has
  no fork branch and calls `DatasetService.CheckEmbedding` (`service/dataset/embedding.go:40`). **Broken in the lab
  today** (probe on TCM `415b04a6…`, chunk_num > 0): `{"code":500,"message":"failed to count chunks for dataset …:
  qdrant contract operation unsupported: search filter map[available_int:1 kb_id:…] (fork datasets are retrieved
  through POST /api/v1/retrieval)"}` — `docengine.go:351-366` admits a `doc_id`-only filter. Lab defect, not
  production.
- **Go check vs the fork** (where it would run): text `title_tks` / `content_ltks` (tokenised, `embedding.go:106-107`)
  instead of `docnm_kwd` / `question_kwd`-or-`content_with_weight`; two encode calls instead of one; mixed vector
  only when both exist; `match_mode` "title_and_content" aggregated over samples (fork: last sample,
  "title+content"); zero samples → **success** (`:81-86`; fork refuses); dimension mismatch → 102 without the
  "Embedding failure." path; sample cap 32 (fork none); requester access via `CheckDatasetAccess` (fork
  `accessible`).
- **Go encoder.** `NewEmbeddingModel` for HuggingFace (`internal/entity/models/huggingface.go:123-190`) posts
  `{"inputs"}` to `<embed-url>/<model>` and parses an OpenAI `data[]` body: not the fork's runtime protocol (no
  `mode: passage`, no `task: retrieval`, other path). Go cannot reproduce the stored passage vectors of the lab's
  jina-v4 datasets, so a Go-native check cannot reach the fork's verdict for them.
- **Gateway shapes for a sidecar-side check** (`vision_sidecar/test_canonical_query.py:40-142`): by-id text
  retrieve with the dense vector is recorded (S17); a filter-only scroll on `{available_int, kb_id}` is **not** (the
  nearest are S16 `FILTER_DOC`, S21 `{available_int, id, kb_id}`). A sidecar check needs one new admitted shape (and
  its count/total, which the scroll chain gives).
- **UI** (`web/src/pages/dataset/setting/embedding-select.tsx:26-43`): on an edit with the selector disabled, the
  select calls `checkEmbedding` after `field.onChange`; any `code !== 0` reverts the field to the old value; the save
  is the later form submit (so the PUT guard is the backstop; today the check route's 500 reverts every change).

## 3. Design-relevant facts and options (for the design, not decided here)

- **A. Fork's `check_embedding` in the sidecar** (query worker or a sibling mode): verbatim fork code, its encoder
  and sampler; Go supplies the kb row and the resolved model config as the retrieval frame does, admits one new
  scroll shape (S-new `{available_int, kb_id}`) plus S17 for the delegated dataset, and calls it from both the PUT
  guard and the check route on the fork profile. Exact parity including the random sample.
- **B. Go-native port**: extend the Qdrant engine `Search` for the `{kb_id, available_int}` window, port the fork's
  text inputs and verdicts, and port `HuggingFaceRetrievalRuntimeClient` into Go's HuggingFace model. Duplicates fork
  code the sidecar already carries; parity only as good as the encoder port.
- Either way: `model_changed` needs Go's `tenant_embd_id` resolution to equal the fork's (`get_by_id` first, then
  `resolve_model_id`); Go uses `ResolveInfo(...).ID` (`fork_routes.go:525-528`) — equivalence not yet verified for the
  three lab ref shapes. The guard reads `kb.chunk_num` (counter): a dataset with a counter and no points (seen in the
  lab, inv-171 finding) refuses with "No embedded chunks are available to compare.".
- Placement: inside `updateForkDatasetPass` the check would run inside the row-lock transaction (encodes take
  seconds) and twice on the vision path; the fork runs it before any store step and before the write, outside any
  lock. A design must say where the call sits relative to the transaction and the two passes.
- Pins: the fork's guard block and message can be recorded by `harness/gen_fork_settings_golden.py` (ast-extracted
  route blocks, per-case fixtures for `check_embedding`); the sampler is deterministic when `total ≤ n` (all
  offsets), which a fork-generated golden can use.
- Deploy: no lab-data step; a sidecar change in the main checkout needs 0 RUNNING first.

## Amendments after review r1 (`review_fset4_enum_r1.md`, gpt-6-astra, SHIP WITH FIXES; F1 and F15 re-checked by the main agent)

1. (F1, High) The vision path runs `updateForkDatasetPass` **three** times: `fork_routes.go:379`, under the lock
   `fork_vision_settings.go:262`, the store steps `:268-273`, then `:275` with `held`. A random-sampled guard inside
   the pass could refuse after the vision store steps ran, which the fork never does (its guard precedes every store
   step). The guard must run once, before any store step, outside the row-lock transaction.
2. (F15, High; lab defect) Go accepts any `<name>@Builtin` embedding ref: `GetBuiltinEmbeddingModel`
   (`internal/entity/models/builtin.go:172`) always returns a driver, so availability passes, and the fork PUT writes
   `embd_id=<name>@Builtin`, `tenant_embd_id=NULL` on a dataset with chunks today. The fork refuses the ref
   (LookupError, 102). In the lab this is the only path where `model_changed` is true. Code-read only (no PUT sent).
3. (F2, F9, F10) Ref-shape matrix: for the three stored lab shapes Go and the fork resolve the same id
   (`@jina-runtime@` → `371717c0…`, `@default@` → `2c388462…`, the id → itself), so `model_changed` is false in both.
   They differ when the `default` instance is missing or for `model@provider` (the fork falls back to the sole active
   instance, Go refuses) — API only. The selector's value is the tenant_model id, so both halves of the AND matter.
   The fork's `resolve_model_id` raises; Go swallows the error and writes NULL (`fork_routes.go:525-528`).
4. (F3) Rounding: the fork compares `round(mean, 6)` over unrounded sims; Go rounds each sim to 6 and the mean to 4
   (`service/dataset/utils.go:319`): a mean of 0.89996 is refused by the fork, accepted by Go.
5. (F4) Encoder exceptions: fork → 102 "Embedding failure. …"; Go → 500. Correction: Go's dimension-mismatch
   message does start with "Embedding failure." (`embedding.go:137`).
6. (F5) Cost: each of the 1 + n searches is a full scroll (256 points/page, full payloads); TCM `415b04a6…` (41,750
   chunks) is about 980 pages per check (estimated from chunk_num). The check cannot run inside the row-lock
   transaction.
7. (F6) No lab fixture exercises a real model change: one embedding tenant_model per tenant, tenant_llm empty, the
   HuggingFace / OpenAI-API-Compatible / VLLM catalogs list no embedding model, TEI off. The design needs a pass
   fixture (a second jina-v4 instance) and a refusal fixture.
8. (F7) The settings page sends only `:`-keyed parser_config, which the fork PUT refuses before the embedding block
   (`errForkSettingsPage`): until the frontend gate lands, the PUT guard is reachable through the API only.
9. (F8) Option A is not verbatim-runnable in the worker: `check_embedding` calls `resolve_model_config`, which the
   worker denies (`DENIED_LOOKUPS`, `canonical_query.py:48-51`). Go would send the kb row, the requester-tenant
   availability verdict and the owner-tenant resolved config; a new worker operation and delegation kind.
   Gateway: one new text scroll shape (`must kb_id` match-any, `must_not available_int < 1`, limit 256, payload, no
   vector, offset continuation); S17 is already admitted for this use.
10. (F11-F14, Low) `match_mode` is the last valid sample's; `check_num ≤ 0` differs on the public route; the
    migration back-fill cannot run on the rc2 lab DB; an instance's base_url change swaps the encoder under an
    unchanged `embd_id` (fork has the same gap).

Verified clean: §1 fork facts (Qdrant filter cite is :612-616), the missing-`available_int` case, all three lab ref
shapes encode through the runtime `/embed` with `mode: passage`; only `UpdateForkDataset` writes the columns on a
fork-profile row; Go's HuggingFace client posts `{"inputs"}` to `/hf-inference/models/…` behind `model-egress:18080`
(the wrong path and payload for the runtime).
