# WP9 U11 design v2: abstain export and A/B producer

v2: review r1 (sol) folded (`review_wp9_u11_r1.md`, SHIP WITH FIXES, 4 Medium, 4 Low). Each finding was checked
against source before folding; none was rejected. Coordinator decisions of 2026-11-10 applied:
- #1 merge oracle: §3.3, U11b, AE-8b;
- #2 NaN wire: §3.5, AG-8;
- #3 attempt fields: §3.5, AG-2;
- #4 acceptance: §6 step 3, G-a;
- #5 `pyvalue.Equal`: §3.3, U11b, AE-3b;
- #6 DONE predicate: D30;
- #7 A/B refusal: AB-16;
- #8 `VisionCollection`: §3.5, AG-2.

Date 2026-11-10. Branch `spike/go-qdrant-rc1`. Inputs:
- `wp9_u10_abstain_enumeration.md` v2, sol r1 folded (`review_wp9_u10_r1.md`), with its 18 "Decisions for U11";
- `wp9_design.md` v2.1, reviews closed: U11 row (:365), §3.8, D14/D15, pins A1-A5/A2b, and the store primitives
  owned by U1/U6.

The operator decisions of 2026-11-10 in the brief are binding. They are applied in §3 and named by row.

This is a design only: no code. No container, DB or network was touched. `/home/jo/rf/ragflow_p1` was read only for
the two scripts. Fork paths are abbreviated as in U10: AE = `artifact_enrichment.py`, gold =
`artifact_gold_service.py`, ev = `abstain_eval_service.py`, CE = `vision_sidecar/canonical_enrich.py`. Each of them
is byte-equal to its copy under `vision_sidecar/vendor/`, which is the copy cited.

Review tier: sol for this document. At code time, astra runs once and narrowly on the wire diff (§9).

## 0. Shape in one paragraph

Two operator commands run in the ingestor: `ragflow_server --fork-abstain=export --dataset <id> [--doc-id <id>]` and
`--fork-abstain=ab --dataset <id> --model <ref> [--language <l>]`. Go reproduces each script's orchestration: the
KB and document reads, the per-document checks, the lock, the store I/O, the merge, and the output and exit codes.

A new one-shot sidecar mode, `fork-abstain.v1` (`vision_sidecar/canonical_abstain.py`), calls the vendored library
functions at the scripts' own call shapes. It does not execute the scripts:
- the export makes **one call per DONE document**, over the existing dry-run enrichment gateway attempt, without
  any gateway change;
- the A/B makes **one call per run**, over a new dataset-scoped `Abstain` gateway attempt that admits two object
  reads only.

The merge of prior and fresh records is a Go port of `merge_exported_candidates`, golden-pinned. It carries the
S5(a) fix. The S11 fix stores the reading-order member ids in each record, and the A/B builds its candidates from
them. No vendored file changes.

## 1. Hard facts (re-verified this session)

| # | Fact | Evidence |
|---|---|---|
| K1 | Both scripts orchestrate around library calls. Nearly every crossing they make (KB/document reads, the store, the model) has no lab adapter. No copy is vendored | U10 §1-§3; `ragflow_p1/scripts/export_abstain_candidates.py:31-97`, `run_abstain_ab.py:25-70` |
| K2 | The library functions the scripts call are pure or already bounded in the sidecar:<br>- `abstain_candidates_for_labelling` (AE:976-987);<br>- `load_ordered_chunks_for_enrichment` (wrapped by CE `dry_run`, CE:700-714);<br>- `build_candidate_record` and `merge_exported_candidates` (gold:172-220);<br>- `labels_from_records` and `run_abstain_ab` (ev:32-105);<br>- `adjudicate_decisions_for_eval` (AE:1246-1265) | vendored files, byte-equal (U10 scope facts) |
| K3 | `canonical` holds dataset, document, parse generation, grouper version and the **sorted** member ids. `generator_version` is not part of it, so bumping that version leaves `candidate_key` unchanged and label carry-over intact | gold:59-79, 172-194 |
| K4 | The enrichment gateway's text id sets gate **writes** only. Reads are not filtered by them | `textChunks`/`textStorage` used only in `checkGroupPoint`, the W10 check and `checkStampPoints` (`internal/ingestion/forkindex/enrichment.go:193,231,298`) |
| K5 | A dry-run enrichment attempt admits exactly these reads: the Qdrant get, exists, points, scroll and count calls, `/state/*`, `/objects/get` and `/objects/exists`. It refuses everything else before any route | `enrichment.go:107-129`; `gateway.go:395-398` |
| K6 | `forkindex.New` requires a `DocID` except on a visual-graph attempt. `initEnrichment` requires a non-empty `Generation` | `gateway.go:274-276`; `enrichment.go:139-141` |
| K7 | `record` keeps a refusal only for status 403, 404, 405 or 413. `serveObjectGet` answers a failed read with 500, which is therefore not a refusal. `serveObjectExists` admits only an enrichment attempt; it answers a backend failure 502 and records it with `recordBackend` | `gateway.go:529-540`; `visiongateway.go:455-476`; `enrichment.go:423-450` |
| K8 | `Gateway.Stop` on an attempt without mutations only waits for in-flight calls and logs | `gateway.go:344-361` |
| K9 | `ProcessSidecar.Enrich` reads the document's point ids, then takes the tenant lock **exclusive** and runs the settings fence before the call. On a missing collection the point-id read fails first (U10 E10) | `internal/ingestion/forkrun/enrich.go:243-282` |
| K10 | `Image2TextConfig` refuses an empty id, a legacy id and another tenant's provider with `ErrVLMModelRefused`. A store read error is not a refusal. In stub mode `ChatEndpoint` rewrites `api_base` to the stub URL; in cloud mode it keeps the real base | `forkrun/chatmodel.go:97-118, 150-153, 378-396` |
| K11 | `DocumentDAO.ListByKBIDWithOptions` is the port of `get_list`: inner joins `file2document`/`file`, left join `user_canvas`, newest task per document. Its status expression is the task's status, or `document.run` (`'3'` → `COMPLETED`) when the document has no task. It also selects the task's `pipeline_log_id` | `internal/dao/document.go:150-235` |
| K12 | `KnowledgebaseDAO.GetByID` filters `status = valid`. The fork's `get_by_id` filters nothing | `internal/dao/kb.go:148-155` |
| K13 | Lab parses and lab imports both write a COMPLETED `ingestion_task` with a `pipeline_log_id`. A fork-run parse requires one | `forkquery/labdata/columns.go:57`; `forkrun/runner.go:257` |
| K14 | Fork storage:<br>- `get`: `NoSuchKey` → `None`; any other error → one retry → `None`;<br>- `obj_exist`: any error → `False`;<br>- `img_id_exists`: catches → `False`;<br>- `id2image`: `None` for an empty or malformed id or a failed read | `vendor/rag/utils/minio_conn.py:176-216`; `vendor/rag/utils/base64_image.py:178-234` |
| K15 | The eval path passes no `take_call`, builds no `_DecisionStore`, resolves the bundle once, and passes `partial(settings.STORAGE_IMPL.get)` and `partial(…obj_exist)` as **method values** (called with keywords `bucket=`, `fnm=` / `filename=`) | AE:1246-1265, 1047-1093 |
| K16 | `save_ab_result` payload: `{dataset_id, model_id: str(model_id or ""), computed_at: UTC isoformat, decisions, ab_result}`. S4 and S5 are both written with `json.dump(ensure_ascii=False, indent=2)`. The A/B's stdout uses `json.dumps(indent=2)` with the default `ensure_ascii=True` | ev:114-140; gold:148-163; ab:66-69 |
| K17 | `pyvalue.JSONDumps` is `json.dumps(ensure_ascii=False)` without `indent`. It writes NaN and ±Infinity by name and floats by `repr` | `internal/pyvalue/json.go:442-472` |
| K18 | `parseArgsFrom` rejects positional arguments and treats modes as flags. `--migrate` returns after `dao.InitDB`, before the engine, Kvrocks, storage and MQ are initialised | `cmd/ragflow_server.go:146-157, 515-525` |
| K19 | The sidecar dispatches on `schema` in `main`. `failure_code` maps any exception to a fixed code. Each mode has a budget (`enrich` 3 h) | `vision_sidecar/canonical.py:436-445, 486-512, 412-434`; `canonical_bootstrap.py:221` |
| K20 | The chat stub matches adjudication requests by list equality on the `member_ids` it receives. With S11 fixed it receives the crop-order ids, as the enrich lane sends (AE:684) | `vision_sidecar/harness/chat_stub.py:18-28, 209` (U10 M6; review r1) |
| K21 | U1 (`fork_sidecar.eval_store`, `artifact_gold_dir`, the `abstain` block with `endpoints`) and U6 (safe id, confinement, lock, `read_records`, `gold_summary`, `read_ab_result`) are not built yet. U6's pins cover the **reads** only (`wp9_design.md` S9) | `wp9_design.md:355,360,408` |
| K22 | `datetime.isoformat()` of an aware UTC datetime is `YYYY-MM-DDTHH:MM:SS[.ffffff]+00:00`. The fraction is omitted when the microsecond is 0 | CPython datetime contract |
| K23 | Register entries S5(a) and S11 give fix directions that this design applies in the lab | `docs/develop/production_bug_register.md:2798-2815` |

## 2. Impact checked

The CodeGraph CLI was run from `/home/jo/rf/ragflow_go`. Serena is required at code time for the one method-value site,
K15.

| Command | Result | Consequence |
|---|---|---|
| `codegraph callers forkindex.New` | 6 test harnesses + `tools/golabforkindex/main.go:88` | The scope rule gains `Abstain`. Existing attempts keep the same validity; their harness tests are the gate |
| `codegraph callers dryRunRead` | only `ServeHTTP` (`gateway.go:395`) | The abstain choke is a sibling check at the same place |
| `codegraph callers Gateway.serveObjectGet` / `initEnrichment` | `ServeHTTP` only / `New` only | `serveObjectGet` is unchanged; `serveObjectExists` changes one admission condition |
| `codegraph callers ProcessSidecar.Enrich` | `Runner.Enrich` + 7 tests (incl. `TestEnrichHoldsTheTenantLockExclusive`) | **Not reused**: it takes the tenant lock and runs the point-id preflight (K9). New sibling methods instead |
| `codegraph callers Runner.Enrich` | `runForkEnrichment` + tests | Unchanged |
| `codegraph callers Image2TextConfig` | `forkModels` wrapper (`fork_document.go:171`) + 3 tests | Reused unchanged by the A/B |
| `codegraph callers ChatEndpoint` | `admitModels`, `Runner.Enrich`, toc test | Reused unchanged |
| `codegraph callers ListByKBIDWithOptions` | `ListByKBID` + 5 DAO tests | Reused unchanged. The export adds a helper that applies the same status expression and task join to one document |
| `codegraph callers SQLStore.ObjectInventory` | `Runner`'s interface only | A dataset-scoped sibling read is added; the existing one is unchanged |
| `codegraph callers JSONDumps` | 4 non-test callers | Not changed. A sibling `JSONDumpsIndent` is added |
| `codegraph callers parseArgsFrom` | `cmd/args_flag_test.go` (positional, unknown flag, missing value, numeric tests) | The new flags join that table. Those tests stay green |
| `codegraph callers isolate --file vision_sidecar/canonical_bootstrap.py` | `run_plan/enrich/vg_mode`, `main` of canonical, validate and admit | `ABSTAIN_MODE` joins `BUDGETS`. Existing modes are unchanged |
| `codegraph callers allow_endpoint --file …canonical_bootstrap.py` | index, enrich and vg modes; query and answer mains | The abstain mode calls it with its own `endpoints()` |
| `codegraph callers request_schema` | `main` only (`canonical.py:502`) | One more `elif` branch in the dispatch |
| `codegraph callers bounded_adjudicator`, `EnrichStorage`, `EnrichRun.install` | CE `install` and enrich and vg tests | **Not reused** by the abstain mode (Decisions 10, 11) |
| `codegraph callers read_enrich_request` | `run_enrich_mode` + tests | Not reused (Decision 18): the abstain mode has its own reader |
| Serena `find_referencing_symbols` on `STORAGE_IMPL.get`/`.obj_exist` (to run at code time) | the method values at AE:1260 and AE:1263 (K15) | `AbstainStorage` keeps the exact signatures `get(bucket, fnm, *a, **kw)` and `obj_exist(bucket, filename, *a, **kw)` |

**Vendored tree:** no file under `vision_sidecar/vendor/` changes, and `vendor_tool.py verify` is unaffected. Both
fixes live in lab code: S5(a) in the Go merge, S11 in `canonical_abstain.py`.

### New guards and the writers they reach

| Guard | Writers it can fail | Reach |
|---|---|---|
| Endpoint guard `abstain_model_endpoint` (pin A1) | S5 write of the A/B command only | Runs in the A/B command before the sidecar is spawned. No other command builds an abstain request |
| `abstain_busy` (D14, applied to both commands) | S4 (export), S5 (A/B) | `<id>.lock` is taken only by these two commands. The human label editor takes no lock (`wp9_design.md` S4 row): runbook rule (§3.4) |
| `Abstain` gateway choke | none: the attempt has no write route | Only `ProcessSidecar.AbstainAB` builds an `Abstain` attempt |
| Record-shape guard `abstain_record` (D18, D23) | S5 write of the A/B | Only the A/B reads labelled records for adjudication. R8 (U6) reads the same file without this guard |

## 3. Decisions

### 3.1 The 18 decisions of U10

The default is fork parity. A deviation is named as a D-row in §3.5. A change to the reviewed WP9 design is named
as an X-row in §3.6.

| # | Decision | Reason |
|---|---|---|
| 1 | **Export: one sidecar call per scanned DONE document, then one Go merge under the D15 lock.** The lock spans all N calls. **A/B: one sidecar call per run** over a dataset-scoped `Abstain` attempt (X3) | The export follows the operator. The per-document calls *are* the fork's loop (export :56-81), and every enrich adapter is scoped to one document (U10 surprise 1), so parity costs nothing; the export needs no gateway change (K4, K5).<br>The A/B is rejected per document for three reasons:<br>(i) a deleted document's record needs an invented generation (K6);<br>(ii) per-document calls would split `adjudicate_decisions_for_eval`, the `len(raw) == len(records)` check, the all-`lane_off` check and `run_abstain_ab` across processes;<br>(iii) Decision 10 needs a gateway change in either shape (K7: `serveObjectExists` admits enrichment attempts only). |
| 2 | **DONE list: `DocumentDAO.ListByKBIDWithOptions` with `RunStatuses ["COMPLETED"]`**, ordered by `create_time` descending, all pages. The per-document re-check (export :56-69) applies the **same** status expression to that one document (helper `DocumentIngestionStatus`, U11f) | It is the port of `get_list`, with the same joins, order and `run` fallback (K11). The enrich lane's `current()` adds `progress == 1` and a generation check that the fork's export does not make. Where the status comes from differs from the fork's: D30 |
| 3 | **`parse_generation` = the newest ingestion task's `pipeline_log_id`, as is (a string).** A DONE document without one is skipped with a warning and is **not scanned** (D20) | The gold docstring names "the stable revision signal enrichment already fences on" (gold:12-13). In the lab that signal is `pipeline_log_id` (K13; U10 surprise 6). It is stable across exports of one parse and changes on a reparse. Form: D19 |
| 4 | **Export result = the built records**: per document, `{schema, request_id, op, scope, records}`. Each record comes from vendored `build_candidate_record` plus the S11 field (§3.3). **`exported_at` is stamped in the sidecar**, per record at build time, as in the fork. Request gates: Decision 18 | The record carries the preview and the crops (gold:182-194). `dry_run` returns counts only |
| 5 | **Prior records: read in Go** with U6's `read_records` port (a list or a dict with `records`; keyless entries dropped; a corrupt file is refused with the fork's message). They never cross to the sidecar | This follows from Decision 1's Go merge. One implementation of the read semantics exists (U6), and R8 uses it too. The order changes slightly: D26 |
| 6 | **`--doc-id` kept.** Go re-checks, in the fork's order: the document exists, belongs to the KB, and is DONE (Decision 2's expression). A failed check is a warning and a skip | Fork parity (export :47-69) |
| 7 | **`--language` kept**, default `English`. It is passed to `LLMBundle(lang=)` unchanged; any string is accepted | Fork parity (ab :77) |
| 8 | **`labelled_records` filter in Go** (label is the str `merge` or `split`; Python `in` on a tuple of str). The sidecar runs vendored `labels_from_records` on what Go sends | Go needs the count before anything is spawned (the empty case, ab :37-39). The filter is a one-line predicate pinned in U6's goldens |
| 9 | **The A/B's slot rule: the ref is the command's model**, `pyvalue.Strip(--model)`, resolved by `Image2TextConfig`, then `ChatEndpoint`, then the endpoint guard. The dataset picker plays no part | The fork's `--model` is free (A7). `pyvalue.Strip` is Python `str.strip`, the fork's own strip at AE:1031 |
| 10 | **A missing or out-of-set crop maps to `no_crop`; it never ends the process** (operator). `AbstainStorage.get` returns `None` for a key outside `object_keys` and for any non-200 answer except 403. `obj_exist` returns `False` for an out-of-set key and for a non-200 answer. A 403 is a wiring error and ends the process | This reproduces K14: missing → `no_crop`; exists but unreadable → `error`; storage down → `no_crop`. The key set is the dataset's inventory: D21 |
| 11 | **No call cap, no decision store** (operator). `_adjudicate_candidate` stays unpatched (so `take_call=None`), and `bounded_adjudicator` is not installed. `_DecisionStore` is replaced by a class whose construction raises `SideEffectDenied("decision_store")`, so a reach would be loud. The eval path never constructs it (K15) | Fork parity (U10 surprise 4). The metric scores `error` as abstain, also fork parity; what is removed is the cap's refusal, which would have produced `error` without any call |
| 12 | **All three `lane_off` producers are admitted.**<br>(a) `--model` strips to empty: Go resolves nothing and sends no slot; `_resolve_adjudication_bundle` returns `None` (AE:1031-1033).<br>(b) An exception in model construction (for example a factory missing from `CvModel`) is caught by the fork (AE:1042-1044).<br>(c) Go refuses the model (`ErrVLMModelRefused`): it sends `vlm_unresolvable: true` with no slot, and the abstain lookup raises `LookupError` for exactly the requested id.<br>Each persists an all-`lane_off` S5, and Go logs the fork's error line. A store read error is a command failure, not `lane_off`.<br>**Guard order:** with (a) there is no endpoint, and `endpoints()` holds the gateway only, so no call is possible and there is nothing to guard. With (b) a slot exists, so the guard runs in Go **before the spawn**. With (c) there is no slot | Fork parity for (a), (b) and (c) (AE:1256-1258, ab :58-62). Legacy ids and foreign providers resolve in the fork but are refused in the lab: D28 |
| 13 | **Go builds and writes the S5 payload**, with the key order of K16. `computed_at` is stamped in Go just before the write, in the isoformat of K22. `decisions` and `ab_result` come from the sidecar as values; `model_id` is `--model` as typed; `dataset_id` is `--dataset` as typed | Go is the single applier (§3.8 of `wp9_design.md`). The values keep Python's value domain (pyvalue). Pin A4 |
| 14 | **Outputs: fork text.** Export stdout: the f-string of export :91-96 with counts from `gold_summary` of the written file and the in-container path. A/B stdout: the JSON of ab :66-69 (indent 2, `ensure_ascii` true). Exit 0 on success. Exit 1 when the KB is missing (fork log line "knowledge base %s not found") and when there are no labelled records (hint, D25). Every lab refusal and failure also exits 1, with one stderr line `fork-abstain: <code>: <detail>` (D27) | Fork parity, plus named lab codes |
| 15 | **Store primitives consumed:**<br>- from U1: root, `artifact_gold_dir`, `abstain.endpoints`;<br>- from U6: S2 safe id, S3 confinement, S5 `read_records`, S9 `gold_summary`, S10 path;<br>- U11e builds the write side: S4 non-blocking lock, S6 write, S5 write.<br>**Contract on U6:** its `read_records` port returns `pyvalue.JSONLoads` values (ordered dicts, `1.0` kept as a float, NaN/±Infinity, big ints), never `encoding/json` values; the R5/H22g precedent. Without it a hand-edited prior loses its floats and key order before the merge, and the S4 rewrite cannot be byte-faithful.<br>U11 does not start before U1 and U6 exist | §4. U6's pin table has no write pins (K21) |
| 16 | **The script's DB reads are replaced at the crossing, in Go.** The KB row is read by id **without** a status filter (fork `get_by_id`). The document row, its `kb_id` and status come from Decision 2. The configs come from `planConfigs(profile, DocumentConfig(doc))`. `name` is `docName(doc)`. The sidecar receives `parser_config`, `kb_parser_config` and `name` and calls vendored `grouping_effective_parser_config`, as `dry_run` does (CE:703-706). No `KnowledgebaseService` or `DocumentService` adapter is installed; both are deny-stubbed | In the lab the fork's configs live in the fork profile, not in the upstream KB column (U10 E3, E7). Enrichment uses the same source (`forkrun/enrich.go:103`) |
| 17 | **Missing text collection: fork parity, with no Go mapping.** The export attempt sends no text id set. Go skips `documentPointIDs` (K4), so the vendored loader's `index_exist` answers `false` through `/qdrant/collections/<c>/exists` (K5) and returns `[]` (AE:155-159). The document is scanned and yields zero candidates | K4 makes the Go preflight unnecessary. Pin AX-17 |
| 18 | **Own request gates, not `check_inputs`.**<br>Export checks exact field sets, `schema`, identifiers, `settings` (`read_settings`), `parser_config`/`kb_parser_config` dicts, `name` a str, and `parse_generation` an identifier.<br>A/B checks exact fields, the scope identifiers, `object_keys` (bucket = KB, no repeats), and the slot: credential-free image2text shape as `_read_vlm_config`, **without** the picker rule, with `ref == model_id.strip()`; `vlm_unresolvable` excludes a slot; cloud mode requires its key.<br>The records are checked as in D18 and D23.<br>No `vision_inputs`, `vlm_inputs`, `vision_model_ref` or `task_scope` | The fork's scripts check only the KB, the document and the labels (Go). A dataset with enrichment off, no picker, or vision on is still exported and A/B-tested in the fork. Pin AX-18 |

### 3.2 Script line → port map

**Export** (`export_abstain_candidates.py`):

| Lines | Fork | Lab |
|---|---|---|
| :104-109 | argparse, `init_settings` | `--fork-abstain=export --dataset [--doc-id]`. Bootstrap: config, logger, DB (no migrate), object storage, then return. No engine, Kvrocks or MQ (K18) |
| :41-45 | KB read; missing → exit 1 | Go, Decision 16; then fork profile required (D24) |
| :47-53 | doc list | Go, Decision 2 / 6 |
| :56-69 | per-document re-check | Go, Decisions 2, 6; generation, Decision 3 |
| :71-81 | config, loader, candidates, records | sidecar `op: export`, one call per document |
| :85 | `persist_export` | Go: TryLock taken **before** the prior read (D14, D15, D26); merge (U11b, with the S5(a) fix); S4 write (U11e) |
| :86-97 | summary, log, stdout | Go (U6 `gold_summary` after the replace and the release); fork stdout text |

**A/B** (`run_abstain_ab.py`):

| Lines | Fork | Lab |
|---|---|---|
| :75-81 | argparse, `init_settings` | `--fork-abstain=ab --dataset --model [--language]` |
| :31-34 | KB read | Go, Decision 16 |
| :36-40 | labelled records; empty → hint; labels | Go: TryLock (D22), U6 read, filter (Decision 8), shape guard (D18, D23); sidecar: `labels_from_records` |
| :44-48 | candidates from records | sidecar, from `crop_member_ids` (S11 fix, §3.3) |
| :49-56 | adjudicate, assert, decisions | sidecar: vendored `adjudicate_decisions_for_eval`. A count mismatch → `BoundaryError("decision_count")`, which Go reads as a failure |
| :58-62 | all `lane_off` → error log | the sidecar reports `all_lane_off`; Go logs the fork's text |
| :64-65 | metric, `save_ab_result` | sidecar: `run_abstain_ab`; Go: payload + S5 write (Decision 13) |
| :66-70 | stdout JSON | Go, `JSONDumpsIndent(…, ensureASCII=true)` |

### 3.3 The two fork defects, fixed in the lab (operator)

**S5(a): stale records of a re-scanned document are dropped.**
- Definition: `scanned` = the documents whose discovery ran to completion in this export. That includes a missing
  collection (Decision 17) and an ungrouped config, both of which yield zero candidates. A document skipped by a
  check (not found, wrong KB, not DONE, no generation) is not scanned.
- The merge keeps a prior record only when its `canonical` is falsy or its `canonical.doc_id ∉ scanned`. That
  covers records of unscanned documents (surprise 5(b), intended retention) and records without a canonical.
  Every fresh record is then appended with the vendored carry-over rule (gold:214-219).
- `prior_by_key` is built from **all** prior records, as in the fork (gold:207), including those the retention
  filter drops. This is **not** the same as vendored `merge(prior', fresh)` over a filtered prior. They differ when
  two prior records share a `candidate_key` and the later one belongs to a dropped document (r1 #1).
- **The golden oracle** (generator in U11b) is therefore the vendored body with exactly one line changed:
  - `prior_by_key` over the full prior (gold:207, unchanged);
  - the retention line (gold:210-213) uses `scanned` in place of `refreshed_docs`;
  - carry-over (gold:214-219) is unchanged.

  The parity cells, where `scanned == refreshed_docs`, are generated from the unmodified vendored function.
- Canonical equality is Python `==` through `pyvalue.Equal` (WP9 U2; r1 #5): dict equality ignores key order,
  `1 == 1.0 == True`, and `NaN != NaN`. Byte or `JSONDumps` comparison is not allowed.
- Evaluation order follows the fork. A truthy non-dict `canonical` raises (`AttributeError` in the fork); the Go
  port fails the export, with no write. A non-hashable `doc_id` raises (`TypeError`); the port also fails.
- The command logs `dropped <n> stale records of <m> scanned documents`.

**S11: reading-order member ids.**
- `canonical_abstain.py` adds `"crop_member_ids": list(candidate["member_ids"])` to each built record, as a new key
  placed right after `crop_img_ids`. That list is discovery's walk order, the order of `crop_img_ids` (AE:684-695).
- `generator_version` becomes `"p2-4a-2"`. The register's fix direction is "generator_version bump"; K3 shows the
  bump leaves `candidate_key` and carry-over unchanged.
- The A/B builds `{"member_ids": r["crop_member_ids"], "crop_img_ids": r.get("crop_img_ids") or [], "reason": r.get("reason")}`.
- A labelled record whose `crop_member_ids` is absent, not a list of str, or not a permutation of
  `canonical.member_ids` (its sorted form must equal them) is refused before any call, with `abstain_record
  <candidate_key>` (D18). Go checks this with code-point sort, which equals Python's str sort, and the sidecar
  re-checks it as a boundary.
- Consequence for fixtures: the chat stub must be keyed on the crop-order ids (K20). This replaces U10 M6's
  "sorted keys".

### 3.4 Command flows and failure states

**Export.** Each step's failure ends the command with exit 1, no S4 write, and the lock released when it is held:
1. Flags, config. The `eval_store` (U1) and `fork_sidecar` must be configured, else `fork-abstain: config: …`.
2. KB by id. Missing → fork log line, exit 1, no file touched (no lock file created for an unknown id).
3. Fork profile. Absent → `abstain_profile`.
4. S2 safe id. TryLock `<id>.lock`. Held → `abstain_busy`, no sidecar spawn.
5. Prior read (U6). Corrupt → the fork's "artifact gold file is corrupt, refusing to proceed (would destroy
   labels)" message.
6. Document ids: Decision 2, or Decision 6 for `--doc-id`.
7. Per document:
   - re-check and generation (skip with a warning, or continue);
   - `ProcessSidecar.AbstainExport`. Its failure codes are a spawn error, a sidecar failure code, a gateway refusal
     (a 403 for any write: the dry run refuses all writes) and an invalid result. Any of them aborts the whole
     export, with no write (pin A5);
   - append the records; add the document to `scanned`.
8. Merge (U11b), then S4 write (U11e). A write failure leaves the prior file intact (temp file + replace).
9. Release the lock, then `gold_summary` (U6), log, stdout, exit 0.

**A/B.** Same failure rule. No S5 write happens before step 8:
1. Flags (`--model` must be present; the empty string is allowed) and config.
2. KB by id. Missing → exit 1. No profile check: the fork's A/B reads only the file and the crops.
3. S2 safe id. TryLock. Held → `abstain_busy`.
4. U6 read, then Decision 8 filter. Empty → the hint on stdout, exit 1 (D25).
5. Record-shape guard (D18, D23).
6. Model (Decision 12):
   - empty after strip → no slot;
   - `ErrVLMModelRefused` → `vlm_unresolvable`;
   - other error → exit 1;
   - resolved but `Ref`/`ModelType` mismatch → exit 1;
   - resolved → `ChatEndpoint`. In cloud mode the key is required. The endpoint `host:port`, derived as the
     sidecar's `_model_endpoint` derives it, must be in `fork_sidecar.abstain.endpoints`, else
     `abstain_model_endpoint`: zero calls, no S5 (pin A1).
7. Object keys. Each labelled record's `crop_img_ids` entry is split on its first hyphen (the vendored
   `parse_storage_composite_id` rule). A key is admitted when its bucket is the KB id and the key is in the
   **dataset's** `fork_object_inventory` (new `SQLStore.DatasetObjectInventory`). Duplicates are dropped.
8. `ProcessSidecar.AbstainAB`:
   - a gateway **refusal** ends the command with no write: the sidecar never asks for an out-of-set key, so a 403
     is a wiring bug;
   - a recorded **backend** note (a failed exists read answers 502) is logged, and the run completes;
   - the result is validated: exact keys; the `decisions` keys are a subset of the sent records' keys; at most
     as many decisions as records.
9. `all_lane_off` → `common.Error` with the fork's text: "model %r did not resolve to a valid IMAGE2TEXT bundle —
   the lane did NOT run (all candidates lane_off); the A/B below is not a real result."
10. Payload, then S5 write, release, stdout, exit 0.

**Runbook rule** (from `wp9_design.md`'s S4 row): edit labels only while no export runs for that dataset. The
file is written with `indent=2`, so it stays hand-editable. An edit saved inside an export's window is lost, as in
the fork. With D22, the same holds for the A/B's window, where the fork's own window was the S5 write only.

### 3.5 Wire: `fork-abstain.v1` and the `Abstain` attempt

**Sidecar mode** (`canonical_abstain.py`; dispatch in `canonical.py` `main`; `ABSTAIN_MODE` in `BUDGETS` at 3 h;
isolation as enrich mode's read set, because the same vendored modules and prompts are read):

| `op` | Request fields (exact) | Installs | Result fields (exact) | `endpoints()` |
|---|---|---|---|---|
| `export` | `schema, request_id, op, scope{tenant_id,kb_id,doc_id}, gateway_url, settings, parser_config, kb_parser_config, name, parse_generation` | `set_engine_settings`; `docStoreConn = qdrant_connection(gateway_url)`; the migration-state **read** seams (writes deny); `DocumentService.get_by_id`, `KnowledgebaseService.get_by_id` deny | `schema, request_id, op, scope, records[]` | gateway only |
| `ab` | `schema, request_id, op, scope{tenant_id,kb_id}, gateway_url, model_id, language, vlm_model_config, vlm_unresolvable, object_keys, records` | `install_model_construction`; `tenant_model_service.get_model_config_by_id = abstain_vlm_lookup`; `settings.STORAGE_IMPL = AbstainStorage`; `_DecisionStore` deny-class; **no** `bounded_adjudicator` | `schema, request_id, op, scope, decisions{}, ab_result{}, all_lane_off` | gateway + the slot's endpoint when a slot is present |

`abstain_vlm_lookup` behaves as follows:
- (scope tenant, `image2text`, `model_id == request.model_id.strip()`) → the slot config with
  `chat_model_key(mode)`;
- with `vlm_unresolvable`, that exact triple raises `LookupError`; any other triple raises `SideEffectDenied`.

Go side (`internal/visioncanonical/abstain.go`):
- the types `AbstainExportRequest`, `AbstainABRequest`, `AbstainExportResult`, `AbstainABResult`;
- `CallAbstain`, with request checks mirroring the sidecar reader. **Frame encoding (r1 #2; fork parity):**
  - the request is a hand-built envelope: the fixed fields are encoded field by field, and the `records` bytes are
    spliced in verbatim from `pyvalue.JSONDumps` of the values U6 read;
  - `json.Marshal` never runs over the frame, because Go's encoder validates `RawMessage` and rejects the `NaN` and
    `Infinity` literals that Python writes and reads;
  - native maps are never marshalled either (they turn `1.0` into `1`; the W14 lesson);
  - so a hand-edited labelled record with NaN or ±Infinity crosses as Python would carry it. The sidecar reader
    parses `records` with `parse_constant` admitting them (the enrich reader's `finite_tree` is **not** applied to
    `records`; it still applies to every other field);
  - the A/B's own results come back finite, and `validateAbstainResult` keeps `finite_tree` semantics on the
    result;
- `validateAbstainResult`, using exact keys and a strict decoder. Records, `decisions` and `ab_result` are decoded
  into the pyvalue domain (`JSONLoads`), so floats and key order survive to the write;
- limits as `SidecarLimits(AbstainBudget)` with `AbstainBudget = 3h + 1m`.

A shared frame file, `vision_sidecar/testdata/abstain_frames.json` (requests and results for each op), is read by
the Python reader tests and by the Go marshal/validate tests.

**Gateway** (`internal/ingestion/forkindex`), the whole diff:
1. `Attempt.Abstain bool`. `New`'s scope rule becomes `(DocID == "") != (VisualGraph != nil || Abstain)`, and
   `Abstain` excludes `Enrichment`, `VisualGraph`, `Chunks`, `Objects`, `Chat`, `VisionCollection` and
   `VisionSettings` (r1 #8), so `initVision` never runs on it.
2. `ServeHTTP` choke, beside the dry-run one: an `Abstain` attempt admits only `GET /objects/get` and
   `GET /objects/exists`. Anything else → 403 refusal, before any route.
3. `serveObjectExists` admits `Enrichment != nil || Abstain`.

`serveObjectGet` is unchanged: a failed read is a 500, not a refusal (K7).

**Process methods** (`internal/ingestion/forkrun/abstain.go`). Neither takes a tenant lock or a run lease, and
neither runs the settings fence: the fork's scripts read without locks, and both attempts admit reads only.
- `ProcessSidecar.AbstainExport(ctx, req, attempt)`: an enrichment attempt with `DryRun: true`, the document's
  `Generation`, no text ids and no object keys;
- `ProcessSidecar.AbstainAB(ctx, req, attempt)`: an `Abstain` attempt with the dataset scope and the admitted keys.
  Its `ObjectExists`/`GetObject` are the store's.

`New`'s required fields (r1 #3; `gateway.go:274-276`) are the same for both attempts:
- `Collection = "ragflow_" + kb.TenantID`, the ordinary text collection the export reads (the A/B reads none);
- `TaskID = request_id`. The export's is `abstain-export-<kb>-<doc>-<unix ns>`; the A/B's is
  `abstain-ab-<kb>-<unix ns>`;
- `KBID = kb.ID`.

The `TaskID` names no ingestion task. It is not persisted, no checkpoint route is admitted on either attempt (the
dry-run choke and the abstain choke refuse `/task/chunk_ids`), and no lease is taken.

### 3.6 Changes to the reviewed WP9 design (X-rows)

| # | Change | Reason |
|---|---|---|
| X1 | The merge runs in Go, not in the sidecar's `persist_export` (§3.8 text; U11 row) | Operator Decision 1. Goldens from the vendored function keep parity (U11b) |
| X2 | The scripts are **not vendored** (U11 row "vendor the two scripts"). Their provenance (fork `c1820fc3f`, both paths) is cited in `ABSTAIN.md` and the module docstring | They would never run: K1, Decisions 1, 16 and the two fixes replace every line. Vendoring dead code breaks the repository rule "prefer deletion" |
| X3 | The A/B uses a new dataset-scoped `Abstain` gateway attempt | Decision 1 reasons (i)-(iii) |
| X4 | D14/D15 are extended to the A/B (D22) | §3.8 already says "no concurrent export or A/B command can interleave" |

### 3.7 Deviations from the fork (continuing `wp9_design.md` D1-D16)

| # | Deviation | Decided by |
|---|---|---|
| D17 | Re-export drops the prior records of every scanned document that has no fresh record (fork: kept, register S5(a)) | operator fix |
| D18 | Records carry `crop_member_ids`, and `generator_version` is `p2-4a-2`. The A/B sends crop-order ids. A labelled record without valid `crop_member_ids` is refused (fork: sorted ids paired with reading-order crops, register S11) | operator fix |
| D19 | `parse_generation` is `pipeline_log_id`, not `str(process_begin_at)`. Labels from fork-written files therefore do not carry over (no production data is migrated) | Decision 3 |
| D20 | A DONE document without a `pipeline_log_id` is skipped with a warning and is not scanned (fork: exported with `""`) | Decision 3; `initEnrichment` (K6) |
| D21 | A crop key outside the dataset's object inventory or bucket is `no_crop`, even if the object exists in the store (fork: any stored key is read) | Decision 10 |
| D22 | The A/B holds `<id>.lock` from the labelled read to the S5 replace and is refused when the lock is held (fork: unlocked read, lock waited for around the write) | X4, D14 |
| D23 | A labelled record whose `candidate_key` is not a str is refused (fork: `json.dumps` would stringify it, and colliding keys would be written twice) | encoding safety |
| D24 | The export refuses a dataset without a fork profile (`abstain_profile`) | Decision 16 |
| D25 | The "no labelled candidates" hint names `ragflow_server --fork-abstain=export` instead of the fork script | Decision 14 |
| D26 | A corrupt S4 is refused before discovery (fork: after discovery, inside `persist_export`). The outcome is the same: no write, exit ≠ 0 | D15 consequence |
| D27 | An uncaught fork exception path (assert, corrupt file, unsafe id) exits 1 with a named stderr code, not a traceback | Decision 14 |
| D28 | A legacy model id or a joined tenant's provider gives `lane_off` (producer (c)), where the fork would run the model | Decision 12; U10 M1 |
| D29 | The unused doc-meta search inside `get_list` (U10 E5) is not made | U10 surprise 8 |
| D30 | DONE (the list filter and the per-document re-check) is the lab's status expression: the newest ingestion task's status is `COMPLETED`, or, only for a document without a task, `document.run = '3'` (`internal/dao/document.go:163-177`). The fork reads `document.run` alone (export :50-53, :66-68). Lab parses and imports write `ingestion_task` (K13) and do not maintain `run`, so where the two disagree the lab scans a different set (r1 #6) | Decision 2 |

Kept at fork parity, and stated so that no reader reads them as deviations:
- no lock on Qdrant or object reads (no tenant lock, no run lease);
- a missing collection yields `[]`;
- no cap and no decision store;
- `--doc-id` and `--language`;
- no `check_inputs` gates;
- all three `lane_off` producers;
- duplicate string `candidate_key`s collapse in `decisions` (last wins) while the count check runs over the records.

## 4. Units

Each implementer brief opens with §1 and the WP9 hard facts, and starts with CodeGraph impact on the symbols it
changes (Serena for K15). Go runs through `GO_LAB_BUILD=… bash docker/go-lab-test.sh <pkgs>`. The sidecar runs the
README commands: host pytest on **named files only**, `pyright` in the lab config, `python3 -B vendor_tool.py
verify`, and the lab-image unittest suite. Check that no ingestion task is RUNNING before sidecar files change
(live bind mount).

| Unit | Job | Input | Output | Failure state |
|---|---|---|---|---|
| **U11a** indent encoder | `pyvalue.JSONDumpsIndent(value, ensureASCII bool)` = `json.dumps(value, indent=2, ensure_ascii=…)`. The goldens come from CPython: `vision_sidecar/harness/wp9_abstain_goldens.py` → `internal/pyvalue/testdata/indent_goldens.json`, and a Python test re-derives them | K16, K17 | pyvalue diff + table test | a cell differs from CPython → U11e and U11f do not start |
| **U11b** Go merge | `abstain.MergeExport(prior, fresh []*pyvalue.Dict, scanned set) ([]*pyvalue.Dict, error)`: the vendored merge with the S5(a) fix (§3.3) and the fork's raise cases. Canonical comparison through `pyvalue.Equal` (U2). The goldens are generated by the oracle of §3.3: the vendored body with only the retention line using `scanned`; the parity cells use the unmodified function | gold:197-220, §3.3; **U2** (`pyvalue.Equal`) | `internal/forkeval/abstain` package + goldens | a cell differs → the function goes back alone; U11f waits |
| **U11c** sidecar mode | `canonical_abstain.py` (reader, both ops, `AbstainStorage` with its **own** GET calls: it cannot reuse `ci.Gateway.get_object`, which raises `SideEffectDenied` on any non-200 (`canonical_index.py:302-306`); the status maps to `None` or `False`, and 403 to `SideEffectDenied`; `abstain_vlm_lookup`, the deny stubs, `endpoints()`); the `canonical.py` dispatch; `ABSTAIN_MODE`/budget; `ABSTAIN.md` (provenance, runbook rule); `abstain_frames.json`; tests over a fake gateway and the chat stub harness | §3.3, §3.5, K14, K15, K20 | sidecar diff + tests | a test is red, or `vendor_tool.py verify` reports drift → stop; U11d does not consume the frame file |
| **U11d** Go wire + gateway | the `forkindex` `Abstain` attempt (§3.5, 3 points); `visioncanonical` abstain types, `CallAbstain`, `validateAbstainResult`; `forkrun.ProcessSidecar.AbstainExport`/`AbstainAB`; `SQLStore.DatasetObjectInventory` | U11c's `abstain_frames.json` | Go diff + tests | **gate**: every existing `forkindex`, `forkrun` (incl. `TestEnrichHoldsTheTenantLockExclusive`) and `visioncanonical` test green and unchanged; a frame mismatch → U11c or U11d goes back alone |
| **U11e** store writes | `TryLock(<id>.lock)` (`O_CREAT\|O_RDWR 0644`, `flock LOCK_EX\|LOCK_NB`; `EWOULDBLOCK` → busy). `WriteRecords` (S6: `mkstemp` prefix `<id>.` suffix `.tmp` in the dir, `{"dataset_id","records"}` through `JSONDumpsIndent(…, false)`, fsync, replace, temp unlinked on any failure). `WriteABResult` (prefix `<id>.abtest.`, same discipline). `pyIsoformatUTC(t)` (K22) | U1 paths, U6 S2/S3, U11a | `internal/forkeval/abstain` store file + fs-seam tests | a missing U1/U6 primitive → U11e does not start (coordinator adds it to U6); a pin fails → this unit alone |
| **U11f** commands | `cmd/ragflow_server.go` flags (`fork-abstain` string, `dataset`, `doc-id`, `model`, `language`), help text, standalone dispatch: after `dao.InitDB` (no migrate) it calls `storage.Init` itself and runs, skipping the engine, Kvrocks and MQ chain that precedes `storage.Init` in `main`; `internal/forkeval/abstain` runner (the §3.4 flows); `dao` helper `DocumentIngestionStatus(docID) (status, pipelineLogID)` reusing the list's status expression and newest-task join | U11b, U11d, U11e; U1 config; U6 reads | Go diff + pins AX/AB | per pin; the binary's `--fork-abstain=export --help` and `=ab --help` must print the usage after the build (exit code as the binary's other help paths, `printHelp` → exit 1) |
| **U11g** register + notes | the S5(a) and S11 register entries gain "lab fix: WP9 U11" with their pins (S5(a): AE-5, AX-5b; S11: AX-6, AB-5) with their production fix steps unchanged; U10 M6's note → crop-order keys. U12 owns L43 and the ledger | U11f merged | docs diff | an entry without its pin ids → U11g goes back |

### Dependency graph

```
U11a ──────────────┐
U1, U6 ─► U11e ◄───┘──┐
U2 ──► U11b ──────────┼──► U11f ──► U11g ──► (U12, U13)
U11c ──► U11d ────────┘
```

- U11a and U11c start in parallel, since neither reads another's output. U11b starts once WP9 U2's
  `pyvalue.Equal` exists (phase A); its golden generator can be written before that. U11e reads U1, U6 and U11a. U11d reads
  U11c's frame file. U11f reads U11b, U11d and U11e.
- U11d and U11c are the wire pair. Astra's single pass takes both diffs together (§9).

## 5. Pins (one per input-shape cell; each mutation-tested)

### Encoder and merge (U11a, U11b)

| Pin | Input shape | Mutant it must kill |
|---|---|---|
| AE-1 | `JSONDumpsIndent`: empty list, empty dict, nested dict in a list, non-ASCII text (both `ensureASCII` values, including a non-BMP char → surrogate pair), `1.0`, a big int, NaN/±Infinity, a key order that is not sorted | `encoding/json` indent (sorted keys, `1` for `1.0`); `ensure_ascii` ignored; `[\n]` for empty |
| AE-2 | merge parity: prior labelled + fresh with equal canonical → label/labeler/labeled_at carried, with fresh's key order (gold:217) | carry-over dropped; old record kept instead of fresh |
| AE-3 | merge parity: equal `candidate_key`, canonical differs in one field → no carry | key-only match |
| AE-4 | merge parity: prior record without `canonical`, or with `canonical: {}` → kept | dropped |
| AE-5 | **S5(a) fixed**: a scanned document with zero fresh records → its prior records dropped | `refreshed_docs` from fresh only (the fork's line) |
| AE-6 | S5(a): an unscanned document's prior records → kept verbatim (5(b)) | every prior record of the dataset dropped |
| AE-7 | prior `canonical` a truthy non-dict (`"x"`, `[1]`) → error, no merge result; prior `doc_id` a list → error | silently kept or dropped |
| AE-3b | prior canonical with the same values but its keys reordered (and `member_ids` equal) → label carried (r1 #5) | byte or `JSONDumps` comparison |
| AE-8 | duplicate prior `candidate_key` → `prior_by_key` last wins, and both prior records are handled by the doc rule | first wins |
| AE-8b | duplicate prior `candidate_key` where the later record belongs to a **scanned zero-fresh** document and the earlier one matches a fresh record: the lookup sees the later record (full-prior `prior_by_key`), so the fresh record stays unlabelled, matching the §3.3 oracle (r1 #1) | `prior_by_key` built over the filtered prior |

### Export (U11c, U11f)

| Pin | Input shape | Mutant |
|---|---|---|
| AX-1 (A2) | fs seam records the order: KB read → TryLock → prior read → each document call → write → unlock | lock taken only around the write (F7) |
| AX-2 (A2b) | lock held by another descriptor → `abstain_busy`, exit 1, zero sidecar spawns | blocking `flock`; no lock |
| AX-3 (A3) | two exports of one parse with a label added between them → label carried (end to end through U11b) | merge bypassed |
| AX-4 | KB missing → fork log line, exit 1, no `.lock` or `.json` file created | lock taken before the KB read |
| AX-5 (A5) | two documents, the second call fails → no S4 write, prior file byte-equal, lock released, exit 1 | partial write; lock leaked |
| AX-5b | **S5(a) end to end**: document reparsed with zero candidates → its records gone from S4, other documents' records intact | fix not wired (`scanned` not passed) |
| AX-6 | **S11 export**: a candidate whose reading order ≠ sorted order → `crop_member_ids` = reading order, right after `crop_img_ids`; `canonical.member_ids` sorted; `candidate_key` equal to vendored `build_candidate_record`'s; `generator_version "p2-4a-2"` | `crop_member_ids` sorted; key computed over crop order; version not bumped |
| AX-7 | Documents: task COMPLETED; task RUNNING; no task + `run '3'`; no task + `run '1'`; no `file2document` row → only the first and third are scanned | `current()` predicate (`progress == 1`); file join dropped |
| AX-8 | `parse_generation` = `pipeline_log_id`; reparse (new id) → new keys and no carry-over | datetime or `process_begin_at` used |
| AX-9 | DONE document with a nil or empty `pipeline_log_id` → warning, not scanned, its prior records kept | exported with `""`; counted as scanned |
| AX-10 | `--doc-id`: not found / other KB / not DONE → warning skip, nothing scanned, all prior kept; valid → only it scanned | checks dropped |
| AX-17 | text collection absent → zero candidates, scanned, exit 0 (vendored `index_exist` path through the dry-run gateway) | Go point-id preflight kept (export fails) |
| AX-18 | dataset with enrichment off, no picker, vision on → exported | `check_inputs` called |
| AX-19 | dataset without a fork profile → `abstain_profile`, no lock taken | profile not checked |
| AX-20 | corrupt prior S4 → exit 1 with the fork's message prefix, zero spawns | corrupt read as `[]` |
| AX-21 | stdout equals the fork f-string for counts `(3,1,1,0,1)` and the path; the summary is read after the write | counts from memory; text differs |
| AX-22 | S4 bytes: non-ASCII preview, a hand-edited prior with NaN → equal to the CPython `json.dump(indent=2, ensure_ascii=False)` golden | `JSONDumps` without indent |
| AX-23 | export request reaching a write route (fake sidecar) → 403 refusal → command fails, no write | refusal ignored |
| AX-24 | per-document config: dataset grouping on, document off, PDF name → candidates equal vendored `dry_run`'s discovery over the same fake-gateway fixture | KB column used instead of `planConfigs` |

### A/B (U11c, U11f)

| Pin | Input shape | Mutant |
|---|---|---|
| AB-1 (A1) | resolved slot whose endpoint (stub mode with a non-listed stub URL; cloud mode with a real base) is not in `abstain.endpoints` → `abstain_model_endpoint`, **zero** model calls (recording stub), zero spawns, no S5 | guard after the spawn; guard skipped |
| AB-1b | Go's guard `host:port` equals the sidecar's `endpoints()` pair for the same slot (frame golden) | different derivation (default port) |
| AB-2 | **Decision 11**: 5 labelled records, `enrichment_vlm_call_cap: 1` in the test config → 5 stub calls, no `error` | `bounded_adjudicator` installed |
| AB-3 | `_DecisionStore` deny-class installed, run completes (never constructed); the gateway refuses `/enrichment/decisions/*` on an `Abstain` attempt | gateway store installed |
| AB-4a | crop key not in the dataset inventory → `no_crop`, no storage call for it | `SideEffectDenied` (process death) |
| AB-4b | key in the inventory, object missing (`GetObject` error, `ObjectExists` false) → `no_crop` | `error` |
| AB-4c | key in the inventory, bytes not an image, object exists → `error` | `no_crop` |
| AB-4d | `crop_img_ids` entry `""` → `no_crop`, zero storage calls | storage called |
| AB-4e | malformed id (no hyphen) → `no_crop` | process death |
| AB-4f | `ObjectExists` backend failure (502) after a failed get → `no_crop`; Go logs the backend note and writes S5 | backend note fails the command |
| AB-4g | crop count ≠ `crop_member_ids` count → `no_crop` before any read | read attempted |
| AB-5 | **S11 A/B**: `crop_member_ids ["b","a"]`, canonical `["a","b"]` → the locator's `member_ids` are `["b","a"]`, and the stub keyed on `["b","a"]` answers `merge` | canonical ids sent |
| AB-5b | `crop_member_ids` absent / `"ab"` / `["a","c"]` / `["a","a"]` → `abstain_record <key>`, zero calls | fallback to canonical ids |
| AB-6a | `--model ""` and `--model "  "` → all `lane_off`, S5 written, the fork's error line logged, no guard error | Go refuses the empty model |
| AB-6b | factory missing from `CvModel` (construction raises) → all `lane_off` | exception escapes (process death) |
| AB-6c | `Image2TextConfig` → `ErrVLMModelRefused` (legacy id) → `vlm_unresolvable` → all `lane_off`, S5 written | command fails; `SideEffectDenied` |
| AB-6d | `Image2TextConfig` store read error → exit 1, no S5 | read as `lane_off` |
| AB-7 (A4) | stub decisions merge/split/abstain/error/no_crop → S5 bytes equal to the golden of vendored `save_ab_result`'s `json.dump` with a fixed clock: key order, `model_id` as typed (`" m "` kept), floats | Go map order; stripped `model_id` |
| AB-7b | `computed_at` at microsecond 0 and ≠ 0 → `…+00:00` with and without the fraction | `Z` suffix; fraction always printed |
| AB-8 | labels `merge`, `split`, `unsure`, `null`, `"Merge"`, `1` → only the first two sent; with none → the hint, exit 1, zero spawns, no S5 | `unsure` included; case-insensitive |
| AB-9 | lock held → `abstain_busy` before any read | A/B unlocked (fork) |
| AB-10 | stdout equals the CPython `json.dumps(…, indent=2)` golden with a non-ASCII model id (escaped) | `ensure_ascii=false` |
| AB-11 | `ab_result` for a fixed decision set equals vendored `run_abstain_ab` (including `None` rates) | metric recomputed in Go |
| AB-12 | duplicate str `candidate_key` in two labelled records → 2 calls, 1 decision, S5 written | dedup before the calls; count check against decisions |
| AB-13 | `candidate_key` `1` (int) in a labelled record → `abstain_record`, zero calls | stringified |
| AB-14 | sidecar result with `decisions` holding a key not sent → result invalid, no write | unchecked |
| AB-15 | `--language "Deutsch"` → the bundle is constructed with `lang="Deutsch"` (sidecar unit test on the constructor argument) | language dropped |
| AB-16 | fake sidecar asks the A/B gateway for an out-of-set key → 403 refusal → exit 1, S5 bytes unchanged (or still absent), lock released (r1 #7) | `Refusal()` ignored by `AbstainAB` or the runner |

### Gateway and wire (U11d; the astra pass)

| Pin | Input shape | Mutant |
|---|---|---|
| AG-1 | `Abstain` attempt: `/qdrant/*`, `/state/*`, `/enrichment/*`, `/objects/put`, `/objects/delete`, `/task/chunk_ids` → 403 refusal before any route | choke missing or after routing |
| AG-2 | `Abstain` with a `DocID`, or with `Enrichment`/`VisualGraph`/`Chat`/`VisionCollection` set → `New` error; `Abstain` with `DocID ""`, `Collection "ragflow_<tenant>"`, `TaskID` = the request id → accepted; the export's dry-run attempt with the same `Collection`/`TaskID` rule → accepted; in both, `/task/chunk_ids` → 403 and no lease or task row is touched (r1 #3, #8) | scope rule unchanged; vision admitted; TaskID left empty |
| AG-3 | `Abstain` + `/objects/exists` for an in-set key → answered; out-of-set → 403 recorded as a refusal | exists still enrichment-only |
| AG-4 | existing `forkindex` harnesses (index, vision, enrich, vg) byte-identical | any regression |
| AG-5 | `AbstainExport` and `AbstainAB` take neither the tenant lock nor a run lease (lock spy) | `Exclusive` taken (blocks ingestion) |
| AG-6 | `CallAbstain` request checks mirror the sidecar's: each frame in `abstain_frames.json` accepted on both sides; each mutated frame (extra key, `vlm_unresolvable` with a slot, a slot `ref` ≠ the stripped model, an `object_keys` bucket ≠ KB, repeated key) refused on both sides | one side accepts |
| AG-7 | result with an extra key, a missing `all_lane_off`, or a non-bool `all_lane_off` → `ErrResult` | lenient decoder |
| AG-8 | A/B request bytes for a record carrying `1.0`, a big int and non-ASCII text: the `records` bytes equal `pyvalue.JSONDumps` of the values U6 read | `json.Marshal` of native maps |
| AG-8b | a labelled record carrying `NaN`, `Infinity` and `-Infinity` in an unread key: the real `CallAbstain` builds the frame (no `ErrLimit`), the Python reader accepts it, and the record round-trips with those values (r1 #2) | `json.Marshal` over the envelope; `finite_tree` applied to `records` |

### Pins of the reviewed design, mapped

A1 → AB-1; A2 → AX-1; A2b → AX-2 and AB-9; A3 → AX-3 and AE-2; A4 → AB-7 and AB-6a (the log line); A5 → AX-5.

## 6. Acceptance (refines `wp9_design.md` §6 A-abstain; U13, after deploy, no paid call)

On a throwaway fork dataset whose parse yields abstain candidates (G-b):
1. Export → exit 0, S4 record count = sidecar candidates, every record with `crop_member_ids` and `p2-4a-2`.
2. Label one `merge` and one `split`. A second export → same keys, labels carried.
3. A/B with `--model` the tenant's image2text model, in stub mode, and the stub keyed on the crop-order ids
   → S5 written. **At least one decision is in {`merge`, `split`, `abstain`}, and the stub's transcript has the
   request line for that candidate with its crop-order `member_ids` and one image per member** (r1 #4: `lane_off`
   reads no crop, and `error` can come from an unreadable crop without any call, so neither proves coverage).
   Record each labelled candidate's inventory coverage (crops admitted / crops). R8 shows both files.
4. An export started while another holds the lock → `abstain_busy`.
5. The stub's log shows every model request. The egress forwarder logs no other host.
6. Log scan: `byte drift|traceback|panic`.

## 7. Gaps (binding on the next step)

- **G-a** Whether every member crop is in `fork_object_inventory` is unverified (U10 "Not verified"). The enrich lane
  reads crops through the same inventory, but no run was observed. Acceptance step 3 decides, with a model verdict
  plus its stub transcript line and the per-candidate coverage record. If it fails, every decision is `no_crop`
  (D21), and the inventory, not U11, owns the fix.
- **G-b** No lab dataset is known to yield abstain candidates. U13 picks or prepares one, or records the cell as not
  runnable.
- **G-c** S5(a) drops human labels of re-scanned documents. They are recoverable only from the store's backups
  (`/home/jo/rf/ragflow-go-lab/eval-store` is in the lab backups). The command logs the dropped count.
- **G-d** A reparse during an export can pair one generation's descriptor with the next parse's chunks. The fork has
  the same race. Not fixed.
- **G-e** The effect of `--language` on the adjudication call beyond the constructor argument is unverified (U10).
- **G-f** One process spawn per document costs the sidecar's import time per document. It is unmeasured; U13
  records the export's duration.
- **G-g** Cloud mode with a local model: possible only by adding that `host:port` to `abstain.endpoints`, and cloud
  mode requires the chat key secret. The lab config lists the stub only (Q5).
- **G-h** The production fix of S5(a) and S11 stays in the register (operator rule). The lab's field name
  `crop_member_ids` may diverge from whatever the fork chooses later. A rebase must reconcile it (U12, L43).

## 8. Not verified (to be checked by the named unit)

- (Checked this session, no longer open: the vendored loader returns `[]` on an ungrouped config and on
  `index_exist` false, before any `search`, `vendor/…/artifact_enrichment.py:155-159`. AX-17 pins it.)
- That `serveQdrant` forwards the loader's scroll on a dry-run attempt with an empty text id set. K4 shows the sets
  gate only writes; U11d tests it through the real gateway with a fake Qdrant.
- U6's lock API: whether it offers a non-blocking take. If it does not, U11e adds `TryLock` beside it.

## 9. Review route

- This design: sol, at most two rounds. Round two ends with the remaining risk, marked as a regression or
  pre-existing.
- Code:
  - sol on each unit diff;
  - **astra once, narrowly**, on the wire pair: the U11d `forkindex` diff (the three points of §3.5), together with
    `read_abstain_request` (U11c) and `CallAbstain`/`validateAbstainResult` (U11d). The question: can an abstain
    attempt write, or reach outside its keys, and do the two readers agree on every field.
- Every brief carries §1 and the WP9 hard facts, and requires an "Impact checked" section (CodeGraph; Serena on K15).

## 10. Operator questions

None. The brief's binding decisions settle the one conflict the inputs contained: §3.8's sidecar merge against
Decision 1's Go merge. It is recorded as X1.
