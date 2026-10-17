# F-Q-21 / PB-3 remedy B, step H: comparison-harness design (2026-10-17)

Design only; no code changes. Revision 2 (2026-10-17): review `review_fq21b_h_design.md` findings 1-12 addressed; whole-selection exclusion (main session); boundary tie rule (operator ruling 2026-10-17). Worktree `/home/jo/rf/ragflow_go-fq21b-h` (branch `fq21b-h`, at `ce58cbd85`, the
merge of remedy B's Python part `596d742a9` and Go part). Inputs: plan `fq21_remedy_b_plan.md` (v3 + O9 + N11 + O10)
Q8 and §4, and the harness as checked in. Line numbers are those of this worktree. `q1e_prodbug.py`,
`q1e_driver.py`, `q1e_data_gates.py`, `q1e_qdrant_proxy.py`, `q1e_common.py` and `test_q1e3_prodbug.py` are
byte-equal to the main tree's (cmp, 2026-10-17). `fq21b_measure.py` and `test_fq21b_measure.py` are not.

H must be correct for the lab after the step-D migration: the 5,009 selected chunk rows keep their payload but have
no `dense`/`sparse`/`text_lexical` vector. Until then it is tested with fakes only.

## 0. Facts this design rests on (verified in this session)

- **F-H1. P3 stage shapes.** P3 sends promoted stage bodies, not the fork's bodies.
  - `extract_stages` (`q1e_driver.py:2137-2186`) turns a text fusion body into one top-level body per prefetch leaf (`promote`, :2117-2124): `text_dense` for `using == "dense"`, `text_sparse` for a sparse query.
  - A text body without fusion becomes `text_single[<using>]` (`top_with`, :2126-2134; S14 dense-only is `text_single[dense]`).
  - So at the `ro` proxy every gated `text_dense` body is a top-level `{query, using: "dense", filter, score_threshold?, limit, params?, with_payload: false, with_vector: false}`.
  - An S14 body has the same shape. The proxy cannot tell the two apart.
- **F-H2. Two has_id clauses.** `case_stages` (:2266-2274) already adds the R8 universe clause (`add_has_id`, :2232-2257) to every filter-bearing node **before** keying, on both sides. The PB-3 exclusion is a second, production-only clause added **after** keying.
- **F-H3. The only after-keying hook is `Core._forward`** (`q1e_common.py:645-653`).
  - It calls `transform(method, path, raw)` when `cfg["exact"]` is set, and records the forwarded bytes as `entry["transformed"]`.
  - `transform` sees neither the cfg nor the stage.
  - `validate_config` (`q1e_common.py:220-252`) allows the keys `mode, read, write, exact, fallback, fq19` and refuses all others.
  - `exact: true` is set only by `cmd_p3` (`q1e_driver.py:2302`, `:2308`).
  - The `ro` server is started per P3 by `ro_server` (:1523-1528) with CLI arguments.
- **F-H4. Recorded answers carry payloads.**
  - The fork's hybrid text body has `with_payload: true` at the top level (`internal/forkquery/testdata/recorded_requests.json`, S2 shape), so P1/P2/P4 text answers hold full payloads.
  - P3 stage answers do not (`with_payload: false`).
- **F-H5. Last real run `r20261015t082728`** (main tree, `compare/`):
  - 82 `text_dense` and 82 `text_sparse` stages, no `text_single[...]` stage;
  - gate (b) `text_dense` 82 passed;
  - `fq21.json` 82 `asserted_deviation`;
  - gate (a) attributions: `downstream` 83, `failed` 21, **no `downstream_fq21_s16`**;
  - V3 labels: `body_difference` 216, `fq16_consequence` 4, **no `fq21_s16`**;
  - data gates: clause counts per dataset equal on both sides (Psychology 203, TCM 4,083, music 722); `none_unmatched` only `330c12bd-…` in TCM on both sides.
  - No text_dense answer on either side ended in a run of equal scores (review, XLMX2/XPMX2).
  - So the selection's 5,009 = 5,008 + 1 per dataset on both sides. Production's 5,424 (plan F25) includes datasets outside the lab.
- **F-H6. Qdrant versions.** Production Qdrant answers `"version":"1.19.0"` (read-only `GET /` on 127.0.0.1:6333, 2026-10-17). The lab is 1.19 too. So `has_vector` filter conditions work on both sides.
- **F-H7. Go side.**
  - `gateway_test.go:589-600` (`retiredUnembeddedClause`) has its own literal clause for the G1 refusal test. It reads no fixture and stays.
  - `recorded_requests.json` is already the pre-clause recording (`9230500d2`).
  - `labdata/textvectors_test.go:21-23` names `fq21b_measure.py`'s `canonical`/`evidence_sha256`/`selection_sha256` as the source of its cross-language golden digests.
- **F-H8. `fq21b_measure.py` depends on the clause machinery.**
  - `load_bodies` (:675-695) calls `pb.fq21_normalise` of the harness named by `--main-harness` (default: the main tree, :149, :1986, :2062).
  - `test_fq21b_measure.py` passes the worktree harness (:424, :743) and reads the clause fixture (:29, :350).
  - `measure --dry-run` loads the bodies after the selection (:1163-1177).
  - Every mode refuses when points already lack dense (:1173-1174). So step M cannot run again after D.
- **F-H10. Production holds every selected row identically.** A read-only probe by the main session (2026-10-17, `prod_evidence_probe.json` in the session scratchpad) retrieved all 5,009 selected rows from production: 5,009 equal in `id`, `kb_id`, `doc_id` and `evidence_sha256`. The strict N3 check (§2.2) therefore passes on today's data.
- **F-H11. Tie membership at the cut-off is real but was caused by PB-3 rows.** The payload-index run `r20261015t201548` (retained `.runtime/q1e/q1e3/retained/fq21b_measure/r20261015t201548/indexes_timings.json`, main tree) shows exact tcm-q7/q8 dense answers differing by 39-42 ids between states of the same lab collection, all at exactly the cut-off score. Those tied points were rows without evidence text (identical `"None"` embeddings), which gate (b) now excludes on production and the lab no longer indexes.
- **F-H9. The harness predicate already has one source.** `q1e_data_gates._string_utils()` (:281-290) execs the vendored `common/string_utils.py` (stdlib only). `has_evidence_text(questions, content, label)` is the C1 predicate; `fq21b_measure.select` (:627-650) uses it with `is_chunk_row` (:594-596).

## 1. Touch-point table

Legend: **del** = delete; **rw** = rewrite; **ren** = rename only; **keep** = unchanged (listed because it reads
something PB-3-related).

### 1.1 Harness modules

| site | today | after H |
|---|---|---|
| `q1e_prodbug.py:1-13` docstring | F-Q-21 = query-time clause, normaliser, `fq21_s16` | rw: F-Q-21 = index-time fix (remedy B). No normaliser. `downstream_pb3_s16`, the PB-3 exclusion, `fq21_row` |
| `q1e_prodbug.py:27-30` `CLAUSE_FILE`, `FQ21_CLAUSE_TEXT`, `FQ21_CLAUSE` | reads `testdata/fq21_unembedded_clause.json` at import | del (q1e_prodbug no longer reads a fixture at import) |
| `q1e_prodbug.py:36-37` `text_collection` | text vs vision/meta collection | keep. New users: the proxy rule (§2.2), `pb3_row` |
| `q1e_prodbug.py:40-45` `is_unembedded_payload` | in-memory clause | del. Replaced by `unevidenced_row(payload)` = the vendored `su.is_chunk_row(payload) and not su.row_has_evidence_text(payload)` (`vendor/common/string_utils.py:159-169`, called through the loader; no re-implementation, §2.5) |
| `q1e_prodbug.py:48-56` `_leaves` | similarity leaves of a text body | keep (used by `_trigger_filter`) |
| `q1e_prodbug.py:59-61` `_clauses` | counts the clause in a leaf | del |
| `q1e_prodbug.py:64-121` `fq21_normalise` | strips one clause per lab leaf | del |
| `q1e_prodbug.py:124-132` `fq21_key_map` | lab key → stripped key for V3 | del |
| `q1e_prodbug.py:136-155` `answer_points`, `_trigger_filter` | answer points; leaf filter | keep |
| `q1e_prodbug.py:158-211` `fq21_s16` | S16 attribution, condition 3 = `is_unembedded_payload` on prod answers | ren to `pb3_s16`. Attribution string becomes `downstream_pb3_s16`. Condition 1 compares the lab's untouched bodies. Condition 3 = `unevidenced_row` on every answered payload (a point without payload does not qualify). Reason text updated |
| `q1e_prodbug.py:214-229` `fq21_row` | clause stripped/missing/unexpected per case | rw: `fq21_row(case, inputs)` = the **PB-3 index-time** row (§2.4) |
| `q1e_prodbug.py` (new) | — | `pb3_selection_load(path, want_sha256)`, `pb3_exclusion(body, selection_ids)` (the one leaf rule, §2.2), `unevidenced_row`, `pb3_predicate_digest()` and the constant `PB3_PREDICATE_DIGEST` (§2.5 S1), the selection digests `canonical`, `evidence_sha256`, `selection_sha256` (§2.5). The string_utils loader moves here from `q1e_data_gates.py:281-290`; the data gates import it from here. No `questions_of`/`is_chunk_row` copy |
| `q1e_driver.py:2343-2392` `derive_filtered` | returns `fq21_rekey(...)` (:2355, :2392) | rw: returns the entries unchanged in key. F entries keep L's key, request and answer. `record` has no `fq21` |
| `q1e_driver.py:2395-2410` `fq21_rekey` | re-keys F by production's body | del |
| `q1e_driver.py:2282-2318` `cmd_p3` | `ro` cfg `{"mode": "record", "exact": true}`; records the universe | rw: reads the PB-3 selection record from `data_gates.json` (`pb3.selection`, §2.3). Starts `ro` with `--pb3-selection <path> --pb3-sha256 <sha>`. Sets `"pb3": true` on the `ro` cfg only. Writes `pb3_selection` {path, sha256, selection_sha256, by_kb} into `result.p3.json`. The lab cfg is unchanged |
| `q1e_driver.py:1523-1528` `ro_server` | serve args | rw: optional `pb3_selection=(path, sha256)` → the two CLI args |
| `q1e_driver.py:2870-2896` `gate_a_qdrant` | normalises lab entries (:2879-2880); returns `fq21` (:2896); aggregation accepts `downstream_fq21_s16` (:2891) | rw: no normalisation (byte comparison of untouched bodies). Returns `pb3` = {lab_unevidenced: [{seq, ids}], prod_unevidenced: n, text_query_bodies_equal: bool} (§2.4). :2891 accepts `downstream_pb3_s16` |
| `q1e_driver.py:2993` (in `input_attribution`, def :2969) | `pb.fq21_s16(...)` | ren `pb.pb3_s16` |
| `q1e_driver.py:3068-3100` `v3_flags(p1, p2, rekey)` | rekey of lab text keys | rw: the `rekey` parameter and the `paths.update(rekey…)` line are deleted. Keys are compared as recorded |
| `q1e_driver.py:3129-3141` `tie_order_equal`, `:3144-3238` `gate_bc` | id/score compare by key; the `set` rule requires every tie run, the last included, to hold the same ids | rw: the boundary rule for the last tie run at `limit` (operator ruling 2026-10-17, §2.2), recording `boundary_tie_members`. Each `text_dense` row is annotated with the XP entry's `pb3_exclusion` record (audit only) |
| `q1e_driver.py:3425-3436` `compare_block` init | `out["fq21"] = []` | keep the key. Also reads `p3_result["pb3_selection"]` |
| `q1e_driver.py:3473` | `v3_flags(..., pb.fq21_key_map(lab_l))` | rw: `v3_flags(p1_end, p2_end)` |
| `q1e_driver.py:3513` | `pb.fq21_row(k, a_row.get("fq21"), p4_row.get("fq21"))` | rw: `pb.fq21_row(k, …)` fed by the P2 and P4 `pb3` records, the case's `text_dense` gate (b) rows, the XL/XP entries and the P3 selection record. It already runs after the gate (b) loop, whose rows it now reads |
| `q1e_driver.py:3539-3565` `v3_explained` | `downstream_fq21_s16`, label `fq21_s16` | ren: `downstream_pb3_s16`, label `pb3_s16` (docstring too) |
| `q1e_driver.py:3623` deviation row name | "F-Q-21 unembedded-text clause (PB-3)" | ren "F-Q-21 PB-3 index-time (remedy B)". Same key `fq21`, same `prodbug_deviation_row` |
| `q1e_driver.py:3794`, `:3809`, `:3876`, `:4259` | `fq21` merge, split, `fq21.json` | keep (key stays `fq21`) |
| `q1e_driver.py:4448-4450` `CRITERIA["fq21"]` | clause text | rw: the index-time text (the criteria_4 ruling text, §5 OQ3), for future registrations only |
| `q1e_driver.py:2105-2108` `STAGE_GATES` | `text_dense` → b, `text_sparse` → drift | keep |
| `q1e_qdrant_proxy.py:16-18` docstring, `:87-91` `transform`, `:94-96` `build_core`, `:99-127` `main` | R9 exact transform; serve args | rw: `serve --pb3-selection PATH --pb3-sha256 HEX` loads and verifies the selection once (refuses to start on a sha256 mismatch, a self-digest mismatch, or a schema error). `transform(method, path, raw, cfg)` applies `pb3_exclusion` then `exact_body` when `cfg["pb3"]`, else `exact_body` alone. It returns the bytes and the exclusion record, stored on the entry as `pb3_exclusion` |
| `q1e_common.py:229`, `:251` `validate_config` | allowed keys | rw: add `pb3`. Refused unless class `qdrant`, mode `record`, and `exact: true` |
| `q1e_common.py:353-356` `Core.__init__`, `:645-653` `_forward` | `transform(method, path, raw)` | rw: the core knows whether a selection is loaded. `pb3: true` without one is refused at `PUT /_q1e/mode` (validate), so the lab deployment, which is never started with a selection, cannot apply it. `_forward` passes cfg and records `pb3_exclusion` |
| `q1e_data_gates.py:260-263` `fq21_filter` | kb + clause count filter | del |
| `q1e_data_gates.py:266-275` `fq21_counts` | per-phase clause counts | rw → `pb3_counts(m, selection)` (§2.5) |
| `q1e_data_gates.py:278-294` `_STRING_UTILS`, `_string_utils`, `strip_markup` | vendored string_utils exec; `strip_markup` has no caller in the harness or its tests (grep, 2026-10-17) | move the loader to `q1e_prodbug`; del `strip_markup` |
| `q1e_data_gates.py:297-303` `embeds_as_none` | `chunk_embedding_text(...) == "None"` | del. After C1 the function returns `""`, never `"None"`: this is the cause of the two expected `DataGateTests` failures |
| `q1e_data_gates.py:306-319` `fq21_classify` | none_unmatched, whitespace, empty-with-inputs | del |
| `q1e_data_gates.py:322-332` `fq21_scan` | per-dataset payload scroll on both sides | rw → `pb3_scan(m, selection)` (§2.5; scroll fields add `id`, `kb_id`, `doc_id`, `content_ltks`). Also the source of a derived re-selection (`--pb3-derive-selection`, §2.3) |
| `q1e_data_gates.py:336-342` `FQ21_BASELINE`, `fq21_baseline` | reads `fq21_none_unmatched_baseline.json` | del (the markup-only row is in the selection now) |
| `q1e_data_gates.py:345-362` `fq21_problems` | equality and baseline | rw → `pb3_problems(counts, scan, selection)` |
| `q1e_data_gates.py:685` `before_after` | key tuple `(…, "fq21")` | rw: `"pb3"` |
| `q1e_data_gates.py:700-705` `take_snapshot(…, fq21=None)` | per-phase `fq21` counts | rw: `pb3=None`, keys `prod["pb3"]`, `lab["pb3"]` |
| `q1e_data_gates.py:709-737` `phase_snapshot(…, gated=None)` | default take is `take_snapshot(m, gated=gated)` | rw: also takes `selection` and passes it to `take_snapshot`; without it the per-phase `pb3` key is never filled |
| `q1e_data_gates.py:751-775` `run_references(rundir)` | returns `(refs, gated)` from the data-gates record | rw: returns a dict `{references, gated, selection}`; the selection is loaded from `gates_record(rundir)["pb3"]["selection"]` (path re-hashed against the record). A dict, not a 3-tuple, so later fields do not break unpacking callers again |
| `q1e_driver.py:1284-1317` `snapshotted` and `default_snapshot` | `references, gated = gates.run_references(rundir)` (:1295); pass both to the snapshots | rw: read the dict; also pass the selection (every phase's `finish(..., snapshotted(...))` call site is covered through this one function) |
| `q1e_data_gates.py:776-813` `data_gates(…, fq21=None)` | scan + problems; record `fq21` | rw: argument `pb3=None` (injected scan for tests) and a required selection path from the CLI. Record `pb3` = {selection: {path, sha256, selection_sha256, by_kb}, counts, scan, n3}. `stop += pb3_problems(...)` |
| `q1e_driver.py:4386` `cmd_data_gates` + its argparse (:4648) | no selection | rw: `--pb3-selection PATH` (required. A run without it stops: the lab is post-D, so every text_dense gate needs it) and `--pb3-derive-selection OUT` (writes a derived selection file and still stops, §2.3) |
| `fq21b_measure.py:581-587`, `:675-695`, `:1166`, `:1589`, `:2062`; `test_fq21b_measure.py:29`, `:350`, `:424`, `:743` | M1 bodies via `pb.fq21_normalise`; the test feeds the clause fixture and the worktree harness | see OQ1 (proposal: the script and its test become self-contained for the historical M1 bodies until they are deleted at B) |
| `fq21b_measure.py:590-624` selection digests | `canonical`, `evidence_sha256`, `selection_sha256`, `questions_of`, `is_chunk_row` | the three digests get one harness home in `q1e_prodbug` (§2.5); the predicate is the vendored one. `fq21b_measure` keeps its own copies until it is deleted (OQ1). Pin N8 proves the harness digests equal the Go golden |

### 1.2 Fixtures, tests, mutation scripts, criteria, Go

| site | today | after H |
|---|---|---|
| `vision_sidecar/testdata/fq21_unembedded_clause.json` | clause fixture | del from the harness. Remaining reader only `fq21b_measure`/its test per OQ1; deleted with them |
| `vision_sidecar/testdata/fq21_none_unmatched_baseline.json` | baseline of rows the clause misses | del |
| `test_q1e3_prodbug.py:30-41` `CLAUSE`, `with_clause`, `lab_text` | clause helpers | del. `text()` stays the lab body too |
| `test_q1e3_prodbug.py:65-66` `EMPTY`, `TEXTY` | payloads | rw: `EMPTY` gains `content_ltks: ""` (chunk row). Add `MARKUP` (`content_with_weight: "</td>"`, `content_ltks: ""`) and `NONCHUNK` (no `content_ltks`) |
| `:71-118` `NormaliserTests` (n1-n6) | normaliser | del n2-n5. n1/n6 → N1 (§4) |
| `:120-175` `S16Tests` | clause-based S16 | rw → N2 (`downstream_pb3_s16`, label `pb3_s16`, lab body = prod body) |
| `:177-221` `RekeyAndRowTests` | rekey, `fq21_row`, V3 rekey | del n9 rekey and the V3 rekey test. Replace with N1b (F keeps L's key) and N3 (new row) |
| `:588-637` `DataGateTests` | clause counts, classify, `embeds_as_none`, baseline | rw → N4. The two current failures (`test_the_none_test_is_the_vendored_chunk_embedding_text`, and the classify test via `embeds_as_none`) disappear with the function |
| `:639-645` `ClauseFixtureTests` | clause fixture == harness clause; the Qwen2-VL bound | rw: keep only the FQ19 bound assertion (rename the class `Fq19BoundTests`) |
| new test classes in `test_q1e3_prodbug.py` | — | `Pb3ProxyTests` (N7, N9), `Pb3GateBTests` (N5), `Pb3RowTests` (N3), `Pb3SelectionTests` (N8) |
| `test_q1e3.py:833` | `fq21={}` kwarg to `data_gates` | rw: `pb3={...}` (an injected empty-selection scan) plus a fake selection |
| `test_q1e3.py:1250-1283` `ReferenceTests` | :1256, :1265, :1274 unpack `refs, gated = run_references(...)`; :1280 mocks `take_snapshot` as `lambda m, gated=None: …` | rw: read the dict (`r = run_references(...)`; `r["references"]`, `r["gated"]`); the mock becomes `lambda m, gated=None, selection=None: …`; new test `test_the_selection_reaches_the_snapshot` (the gated-datasets pattern) |
| `test_q1e_servers.py:299-334` `ExactTransformTests` | exact-only transform through a real proxy | keep the exact-only assertions (cfg without `pb3`: forwarded body == `exact_body(request)`, stored `request` untouched). They now run through `transform(method, path, raw, cfg)`. N7/N9 cases live in `Pb3ProxyTests` (same `ts.Harness` pattern) |
| `harness/q1e_mutation_check.py:19-23` FILES | copies `test_q1e_servers.py`, `q1e_common.py`, `q1e_qdrant_proxy.py`, `q1e_model_server.py`, `gateway.go` | add `harness/q1e_prodbug.py` and `vendor/common/string_utils.py` (the proxy imports `q1e_prodbug.pb3_exclusion`; without them the baseline cannot import) |
| `harness/q1e_mutation_check.py:69-74, 87-89` M15, M16, M21 | exact-string mutants on `_forward`'s `entry["transformed"] = …` line, the transform's POST/QUERY_PATH guard, and a keying mutant calling `self.transform(method, path, raw)` as bytes | rw each against the new lines: M15 on the new storage line; M16 on the new guard; M21 keys on `self.transform(method, path, raw, cfg)[0]` (the new signature returns `(bytes, record)`), so it tests keying, not a TypeError. Same tests (`ExactTransformTests.test_proxy_stores_the_untouched_body_…`) |
| `harness/q1e2_mutation_check.py:35-38` | FILES: `q1e_prodbug.py` + clause fixture | drop the fixture line. Add `vendor/common/string_utils.py` (gate (a) now evaluates `unevidenced_row` on answers, so the q1e2 suites import it at run time) |
| `harness/q1e2b_mutation_check.py:29-32` | same | same as q1e2 |
| `harness/q1e2b_mutation_check.py:492-494` B71 | old string `"downstream_fq21_s16"` | ren in the old-text string |
| `harness/q1e3_mutation_check.py:25-28` | same FILES | same as q1e2 |
| `harness/q1e3_mutation_check.py:258-259` G5 | key tuple with `"fq21"` | ren to `"pb3"` in both strings |
| `harness/q1e3_mutation_check.py:476-478` F2-13 | old text `take_snapshot(m, gated=gated)` | rw: old text is the new call `take_snapshot(m, gated=gated, selection=selection)`, new text drops `gated`. Add F2-13b (drops `selection`) → `ReferenceTests.test_the_selection_reaches_the_snapshot` |
| `harness/q1e3_prodbug_mutation_check.py:36-40` HOST_FILES | clause fixture + baseline | drop both. Keep `vendor/common/string_utils.py` |
| `harness/q1e3_prodbug_mutation_check.py:42-…` HOST mutants | E-M10, E-M11, E-M12, E-M13, E-M14, S16-1..4, AGG, V3-1, V3-2, ROW21, R5-M, R6-a, F2-M, DG1-DG4 | see §4.2 |
| `harness/q1e3_prodbug_mutation_check.py` `go` group | Go synonym mutants | keep (H does not touch Go) |
| `docs/…/q1e3/criteria_3.json` `fq21` | clause rule | **no edit** (immutable chain link). criteria_4.json amends `fq21` (§5 OQ3) |
| `internal/forkquery/gateway_test.go:589-600, 682-687` | G1: the gateway refuses the retired clause (own literal) | keep |
| `internal/forkquery/labdata/textvectors_test.go:21-23` comment | golden digests "by fq21b_measure.py" | rw at the commit that deletes `fq21b_measure.py`: name `q1e_prodbug` as the Python source. N8 keeps the digests honest |
| `docs/develop/audits/…` (plan, reports, reviews) and `production_bug_register.md` mentions of the fixtures | history | keep |

## 2. Target behaviour

### 2.1 Gate (a)

- Lab and production bodies are compared byte for byte as recorded (`qdrant_bodies`). No normalisation step exists.
- A lab text body that still carries the retired clause (an un-migrated tree, or an older run's store) differs from production's.
  - In P4 the inputs are equal, so that is `failed`.
  - In P2 it is `failed`, or `downstream` only by the existing tightened rule (which a clause value cannot meet, since no answer contains it).
- `downstream` attribution is unchanged.
- **`downstream_pb3_s16`** replaces `downstream_fq21_s16`. It covers the lab's `total == 0` document scroll (search.py retry with `doc_id`). The cause: production's (oracle) query answered only rows that the lab no longer indexes. The conditions:
  1. a POST `…/<text collection>/points/scroll` whose filter equals the filter of the nearest preceding lab text similarity query (`_trigger_filter`, untouched body), and that query is bound to no other scroll;
  2. that lab query answered 0 points;
  3. production's query with the byte-equal body (n-th with n-th) answered at least 1 point, and every answered point has a payload with `unevidenced_row(payload)` true.

  A point without a payload, a non-chunk row (for example a TOC or graph row without content), or a row with evidence text makes the scroll non-attributable. It is then paired positionally as today.
- Aggregation at `q1e_driver.py:2891` accepts `downstream` and `downstream_pb3_s16`.
- `derive_filtered` keeps L's keys. Production's P4 replays the lab's answers by the identical body key.

### 2.2 Gate (b): the production-side exclusion

**Where.**
- In the `ro` proxy's after-keying transform (`Core._forward`), on P3 only. P3 is the only phase with `exact: true`; the cfg guard also requires `record` mode.
- The request key and the stored `request` are the untouched body. So production's key equals `stage_request_key(stage)` (`q1e_driver.py:3113-3115`) and the lab's key, and `gate_bc` pairs as today.
- The forwarded bytes are `exact_body(pb3_exclusion(body, selection_ids))`. They are stored as `entry["transformed"]`, with `entry["pb3_exclusion"] = {selection_sha256, nodes: [path], ids: n}` as an audit note only (R4 never trusts it, §2.4).
- The lab proxy is never started with a selection and its cfg never carries `pb3`. The core refuses `pb3: true` when no selection is loaded; `--initial` is validated after the selection is loaded.

**The leaf rule (one function, `q1e_prodbug.pb3_exclusion`; main-session decision 2026-10-17: the whole selection).**
- Scope: POST `/collections/<c>/points/query` with `text_collection(c)` true.
- For every node with `using == "dense"`, both the top level (what P3 sends after `promote`) and every `prefetch` node at any depth: **append** `{"has_id": [all selected storage ids, selection order]}` as a new member of the node's own `filter.must_not` (created if absent; the filter is created if absent).
  - No kb parsing, no subsets. The same clause goes on every dense node, whatever its `kb_id` condition.
  - It is never merged into R8's universe `has_id`, so both stay byte-visible.
  - It sits in the leaf's own filter, so Qdrant applies it before that leaf's `limit` and `score_threshold`.
- **Why the whole selection is exact.**
  - Step M measured exactly this form: `must_not has_id [selection]` with the whole selection inside each dense leaf (`fq21b_measure.py:994-1000`, `with_has_id(..., selection_ids)`) equals the vector-removed state, ids and scores (r20261015t125812, r20261015t201548).
  - Data gate S4 proves the lab carries no text vector for any selected row, so excluding all of them on production removes exactly the points the lab cannot return. Ids outside a leaf's datasets cannot match its `kb_id` filter, so excluding them is a no-op.
  - Over-exclusion cannot hide a lab defect: a lab defect on a non-selected row still shows as a difference.
  - Size: 5,009 ids (about 195 KB per body) against 4,084 for TCM alone.
- Untouched: nodes with any other `using` (`sparse`, `text_lexical`, `vision_*`); vision and `ragflow_doc_meta_*` collections; scroll and by-id routes; the top-level filter of a fusion body.

**What is gated.**
- Only `text_dense` stages are gate (b) (`STAGE_GATES`, unchanged).
- `text_single[dense]` (S14) bodies also receive the exclusion, because the proxy cannot tell them apart (F-H1). They stay `exact_drift`, not gated, as today (OQ2). None occurred in F-H5.
- `text_sparse` stays `exact_drift`. Its differences include the IDF effect of the removed vectors after any rebuild (step M: every sparse score 2-4 %, lexical 1-3 %).
- Exact equality of ids and scores is required for `text_dense`. Order inside exact ties is free (criteria_2 `gate_b.exact_tie_order = set`).
- **Boundary rule (operator ruling 2026-10-17; applies to every gate (b) stage).** Qdrant returns an arbitrary subset of a run of equal scores that straddles `limit`. Under `set`, a stage also passes when all of these hold:
  1. both sides return exactly the stage body's `limit` points;
  2. every run of equal score before the last compares as today (same score sequence, same positions, same id sets; order free);
  3. the last runs have the same score, the same start position and the same length on both sides;
  4. only ids inside that last run differ.

  The row records `boundary_tie_members = {score, only_lab, only_prod}` and the reason "tie membership at the limit (operator ruling 2026-10-17)". Any other membership difference fails as today.
  - Reach: F-H11's 39-42-id differences came from PB-3 rows, which are now excluded or absent. In F-H5 none of the 82 text_dense answers ended in a tie. Expected low.
- `gate_bc` keeps its logic otherwise. Each `text_dense` row gets the XP entry's `pb3_exclusion` copied onto it for audit.
- Whether the exclusion was applied correctly is judged by the PB-3 row (§2.4) from the recorded bytes, so gate (b) outcomes keep their meaning.

**How the selection reaches P3.**
1. `data-gates --pb3-selection <repo-relative path>` (the committed step-D `fq21b_selection.json`; schema plan Q6) loads the file. It verifies the schema and the self-digest (recomputed `selection_sha256(rows, predicate_source.sha256)` == the `sha256` field), runs the precondition gates (§2.5), and records `pb3.selection = {path, sha256 (of the file bytes), selection_sha256, by_kb}` in `data_gates.json`.
2. `cmd_p3` reads it through `gates_record` (a failed data gate already stops P3). It re-hashes the file, and refuses on a mismatch. It starts `ro` with `--pb3-selection/--pb3-sha256`, sets `pb3: true` on `ro`'s qdrant cfg, and writes `pb3_selection` into `result.p3.json` (next to `universe`).
3. The `ro` proxy re-verifies both digests at start.
4. `compare_block` reads `result.p3.json` and loads the same file (sha256 checked). The PB-3 row recomputes every XP and XL forwarded body from it (R4).

**Precondition data gate (N3 of the plan; pin N4 here).**
- For every selected row, one read-only `POST /collections/<text>/points` (retrieve by id, batches of 256, `with_payload: [id, kb_id, doc_id, question_kwd, content_with_weight, artifact_label, content_ltks]`, `with_vector: false`), on production and on the lab.
- Each side must have the point with the same storage id, the same payload `id`/`kb_id`/`doc_id`, and the same `evidence_sha256` as the selection row.
- Comparing `evidence_sha256` on production too means a row re-ingested in production with real text at a shared storage id stops the run instead of being silently excluded.
- Observed on today's production: all 5,009 equal (F-H10), so the strict form is kept.

### 2.3 Selection file at run time

- **Input:** the committed step-D selection (the main session names the path at D). Expected `selection_sha256` `249d5f2e…f4e2` if N10 holds, by_kb TCM 4,084 / music 722 / Psychology 203.
- **Never regenerated silently.** The data gates *compare* each side's current predicate set with it.
- **Re-selection route.** `fq21b_measure` cannot run after D (F-H8), so the harness owns it:
  - `data-gates --pb3-selection OLD --pb3-derive-selection NEW` takes the lab side of the S2 payload scan (payloads only, no vectors needed). It writes a new file in the same Q6 schema: `predicate_source` is the tree's `string_utils.py` path and sha256, and the rows and digests are recomputed by the harness functions.
  - It records in `data_gates.json` why the selection changed: added and removed ids per kb, each tagged with a cause.
    - `predicate` when the S1 digest differs;
    - `new_row` when an id is absent from OLD;
    - `edited` when an id is in OLD with a different `evidence_sha256`;
    - `gone` when an id from OLD has disappeared.
  - The run still stops. The operator registers NEW (with a lab vector migration for added rows, since S4 would fail otherwise) and passes it to the next run.

### 2.4 Deviation row "F-Q-21 PB-3 index-time (remedy B)" (`fq21_row`, key `fq21`)

Per case, inputs:
- the P2 `pb3` record (L vs P answers);
- the P4 `pb3` record (T4L vs T4P);
- the case's `text_dense` gate (b) rows;
- the case's XL/XP entries;
- the P3 `pb3_selection` record and the selection file it names.

Conditions:

| # | condition | evidence |
|---|---|---|
| R1 | the text-collection `points/query` bodies are equal as multisets in P4 (equal inputs) | T4L vs T4P |
| R2 | no **lab** text similarity answer (L and T4L: text-collection `points/query`) holds an unevidenced row: no answered point has `unevidenced_row(payload)`, and no answered id is in the selection (this second check covers answers without payload) | L, T4L |
| R3 | count of production answered points in P (P2) that are selected ids or `unevidenced_row` (informational: the size of PB-3 in production for this case) | P |
| R4 | **recomputed from the stored bytes**, for every P3 `points/query` entry. XP: `json.loads(entry["transformed"]) == exact_body(pb3_exclusion(json.loads(entry["request"]), selection_ids))`. XL: `json.loads(entry["transformed"]) == exact_body(json.loads(entry["request"]))`. The `pb3_exclusion` note is audit only and never consulted. This proves the exclusion is the **only** change besides `exact`, on production, and that the lab got none | XL, XP, selection file |
| R5 | the `text_dense` gate (b) outcomes, including any `boundary_tie_members` (recorded, not re-judged) | gate (b) rows |

Outcomes:
- `failed`: R1, R2 or R4 false.
- `asserted_deviation`: R1, R2, R4 hold, and PB-3 was exercised (R3 > 0, or a `text_dense` stage was sent with the exclusion).
- `passed`: all hold and nothing was exercised.
- `unexercised`: no P4 text query, or no T4 stores.

Aggregation is `prodbug_deviation_row`, unchanged. No new outcome string. `gate_counts`, `EXERCISED_OUTCOMES` and `full_matrix_verdict` are unchanged.

### 2.5 Data gates

**The predicate.** `unevidenced_row(payload) = su.is_chunk_row(payload) and not su.row_has_evidence_text(payload)`. Both functions are the vendored ones (`vendor/common/string_utils.py:159-169`), called through the loader; no re-implementation.
- `fq21b_measure.select` wrapped a string `question_kwd` into a list (`questions_of`). `row_has_evidence_text` iterates it character by character.
- The two rules differ only on a chunk row whose `question_kwd` is neither a list nor null. S2 stops on any such row, so the selection's identity and the harness predicate cannot diverge silently. The harness needs no `questions_of`.

**Once per run, in `data_gates`. Any failure stops the run.**

- **S1. Selection integrity.**
  - The schema matches plan Q6.
  - The recomputed self-digest equals the file's `sha256` field.
  - **Predicate pin by function source, not by file.**
    - `pb3_predicate_digest()` = sha256 over the canonical JSON `{name: source}` of the AST source segments of `chunk_embedding_text`, `has_evidence_text`, `row_has_evidence_text`, `is_chunk_row` and `strip_markup`, plus the module-level names they read transitively (`_HTML_BLOCK_ELEMENTS`, `_HTML_INLINE_ELEMENTS`, `_TAG_RE`, the `html`/`re` imports).
    - It refuses when a referenced global is not a module-level assignment, def or import, so the closure is complete.
    - It must equal `q1e_prodbug.PB3_PREDICATE_DIGEST`, set in H from the C1 predicate that D's selection uses.
    - `predicate_source.sha256` ≠ the current file is recorded (`predicate_file_changed: true`), not a stop.
  - **Why the function digest.** `string_utils.py` is a shared vendored module (`remove_redundant_spaces`, `clean_markdown_block`, …). A whole-file pin would stop every run on an unrelated edit, and after D nothing could regenerate the selection. The function digest changes exactly when the rule that decides membership changes. Then the run stops and §2.3's re-selection route applies.
- **S2. Per dataset and side, scan** (kb-scoped payload scroll, fields as in §2.2):
  - the set of storage ids with `unevidenced_row` must equal the selection's ids for that kb, on **both** sides;
  - a chunk row whose `question_kwd` is neither a list nor null stops the run;
  - also recorded: `whitespace` (non-empty content that strips to nothing) and `blank_questions` (questions all blank), for the register; not gates.
- **S3. N3 retrieve:** both sides, every selected row (§2.2). Transport: production through `prod_qdrant` (host loopback); the lab through `lab_qdrant`'s generic `{method, path, body}` request kind of the helper script (`q1e_data_gates.py:59-101`, the `else` branch), which already forwards a `POST /collections/<text>/points`; no new helper kind.
- **S4. Lab vectors.** For each kb and each name `dense`, `sparse`, `text_lexical`, exact `count`:
  - `must [kb, has_id(sel_kb), has_vector X]` must be 0;
  - `must [kb] must_not [has_vector dense]` must equal `|sel_kb|`. This also catches a new vector-less row that is not in the selection.

  (Counting per kb is bookkeeping only; the transform uses the whole selection.)

**Per phase snapshot (`take_snapshot`, key `pb3`; `before_after` compares it):**
- The selection reaches the per-phase snapshots through `run_references` (dict) → `snapshotted` → `phase_snapshot` → `take_snapshot` (§1.1), the same path as the graph-row datasets (`gated`).
- lab: the S4 counts;
- production: `must [kb, has_id(sel_kb), has_vector dense]` (expected `|sel_kb|`: the oracle side still holds the vectors);
- both sides: `points_count` per kb.

Any change between before and after is a problem, as for the other keys.

**Deleted:** clause counts, `none_unmatched` and its baseline.

**Single source and the golden.** `canonical`, `evidence_sha256` and `selection_sha256` live in `q1e_prodbug`. N8 pins that they reproduce `textvectors_test.go`'s evidence digests for `payloadC1`-`payloadC3` and its `testSelection` sha256 `02064c4d…168f`. Go and Python therefore agree on the selection's identity.

### 2.6 V3

- `v3_flags` compares keys as recorded (no rekey).
- `v3_explained` labels a count flag `pb3_s16` under the existing rules (key bound to an attributed `downstream_pb3_s16` scroll; `0 < p1 - p2 <=` attributed count).
- The `body_difference` set excludes `downstream_pb3_s16` pairs.

## 3. Input-shape table

Code paths:
- **T** = `pb3_exclusion` in the `ro` transform;
- **K** = keying/pairing (`stage_request_key`, `gate_bc`);
- **A** = gate (a) and `pb3_s16`;
- **R** = PB-3 row;
- **G** = data gates.

Cells name the pin (§4); "—" = the path does not see the shape. **Reach** = reachable in the next real re-run (after D, on the PB-3 block):
- Y = yes, observed in F-H5 or certain;
- low = possible, evidence says rare;
- F = fakes only.

Observed leaf forms (LMX2.r20261015t082728, review): 70 dense leaves `match.any` with one kb, 12 with three kbs, no `match.value`, `kb_id` always in the leaf's own `must`, 8 with `doc_id`.

| # | input shape | T | K | A | R | G | expected | Reach |
|---|---|---|---|---|---|---|---|---|
| 1 | `text_dense` stage, filter with existing `must_not` (available_int + R8 has_id) | N7a | N7b, N5a | — | N3d | — | whole-selection `has_id` appended as a second member of the leaf's own `must_not`; keys equal; ids/scores equal | Y |
| 2 | `text_dense` stage whose node has no `must_not` / no `filter` | N7a | — | — | — | — | `must_not` (and filter) created with the one `has_id` | F |
| 3 | dense node of any kb scope: `match.any` one kb / three kbs; `match.value`; no `kb_id` condition; a kb without selected rows | N7c | N5a | — | N3d | — | the identical whole-selection clause in every case | any: Y; value, no kb, kb without rows: F |
| 4 | fusion body with prefetch (as recorded L/P, never sent at P3) | N7e | — | — | — | — | only the dense prefetch node gets the clause; top-level filter untouched | F (P3 sends promoted stages) |
| 5 | S14 dense-only top-level body (`text_single[dense]`) | N7e | N5c | — | — | — | clause added; stays `exact_drift` | F (none in F-H5) |
| 6 | `document_ids`-restricted leaf (`doc_id` any in `must`) | N7a | N5a | — | — | — | as row 1; doc filter kept | Y |
| 7 | vision leaves (`vision_dense`, `vision_global`, `vision_late`, sparse sibling) | N7g | N5b | — | — | — | untouched; gate (b)/(c) as today | Y |
| 8 | `text_sparse` leaf (and `text_lexical`/other text using) | N7g | N5b | — | — | — | untouched; `exact_drift` | Y |
| 9 | lab-side P3 send (XL) | N9a | N7b | — | N3d | — | no transform; the lab core refuses `pb3`; R4: `transformed == exact_body(request)` | Y |
| 10 | `pb3` cfg in P2/P4 (mode pass/replay, exact false) or on a non-qdrant class | N9b | — | — | — | — | refused by `validate_config` | F |
| 11 | `ro` started with a wrong `--pb3-sha256`, an edited file, or a bad self-digest | N9c | — | — | — | N8b | serve refuses to start; `cmd_p3` refuses before it | F |
| 12 | XP forwarded body with the correct clause **plus** one other change (a dropped or edited filter member, a changed limit) | — | — | — | N3g | — | PB-3 row fails (R4 recomputation) | F |
| 13 | recorded bodies from older runs (lab bodies with the retired clause; P3 without the exclusion) | — | — | N1a | N3c | — | gate (a) fails; PB-3 row fails (R1/R4) | F (only if someone recompares an old block with H code) |
| 14 | equal lab/prod bodies, P2 and P4 | — | — | N1a | N3a | — | gate (a) passes; F keeps L's keys | Y |
| 15 | production P answers holding selected / unevidenced rows | — | — | N2a | N3b (R3 count) | — | counted; deviation asserted | Y |
| 16 | lab answer holding an unevidenced row (payload) or a selected id (no payload) | — | — | — | N3c | — | PB-3 row fails | F (only if the migration or a writer regressed) |
| 17 | S16 lab zero-hit scroll bound to a query whose production answer holds only unevidenced chunk rows (incl. markup-only) | — | — | N2a | — | — | `downstream_pb3_s16`; V3 label `pb3_s16` | F (0 in F-H5) |
| 18 | S16 variants: production answers a row with evidence text / a non-chunk row / a point without payload; lab answered points; narrower filter; second scroll; production-only scroll | — | — | N2b | — | — | not attributed → paired positionally → failed | F |
| 19 | gate (b) answers of `limit` points whose last run of equal scores has equal score, start and length, with different members | — | N5d | — | N3d (R5 recorded) | — | passed under the boundary rule; `boundary_tie_members` recorded | low (F-H11, F-H5) |
| 20 | gate (b) tie difference that is not the boundary case: fewer than `limit` points, a different last-run length or score, or a membership difference in an earlier run | — | N5d | — | — | — | failed | low |
| 21 | gate (b) `text_dense` with an id or score difference despite the exclusion | — | N5a | — | N3d (R5 recorded) | — | failed | F |
| 22 | data gates: lab/prod predicate set == selection per kb | — | — | — | — | N4a | pass | Y |
| 23 | data gates: a selected row still has a lab vector (any name); `must_not has_vector dense` ≠ count | — | — | — | — | N4b | stop | F (Y only if D was incomplete) |
| 24 | data gates: an unevidenced row not in the selection (new ingest) on either side; a selected row now with evidence; unequal sides | — | — | — | — | N4c | stop | F |
| 25 | data gates: a chunk row whose `question_kwd` is a string (or another non-list, non-null value) | — | — | — | — | N4f | stop | F |
| 26 | data gates: N3: point missing, payload id/kb/doc mismatch, evidence digest mismatch (either side) | — | — | — | — | N4d | stop | Y for the pass (F-H10: 5,009 equal); failures F |
| 27 | per-phase `pb3` counts change between before and after (either side) | — | — | — | — | N4e | problem | F |
| 28 | selection file: schema error, self-digest mismatch | — | — | — | — | N8b | stop | F |
| 29 | predicate: function digest ≠ `PB3_PREDICATE_DIGEST` (stop, re-selection route); file sha changed but functions equal (recorded, no stop); a predicate function reads a global outside the closure | — | — | — | — | N8c | as stated | F |
| 30 | `--pb3-derive-selection`: added, removed and edited rows, each tagged with its cause | — | — | — | — | N8d | new file in the Q6 schema; run stops | F |

## 4. Pins and mutants

### 4.1 Pins (plan §4 N1-N7 revised; N6 stays dropped; N8, N9 new)

Tests live in `test_q1e3_prodbug.py` (host, stdlib), unless noted otherwise. New host mutants are numbered from M50, so they cannot collide with the existing LAB ids M42/M43/M43b (`q1e3_prodbug_mutation_check.py:380-388`; `main()` selects by bare id across groups, :607-614). The plan's ids are given in brackets.

- **N1a gate (a) compares untouched bodies (rows 13, 14).** Equal lab/prod bodies pass. A lab body with one extra `must_not` member fails with `inputs_equal` in P4. Kills **M50** [M33] (a reintroduced normaliser in `qdrant_bodies`: strip `must_not` members that mention `content_with_weight`).
- **N1b F keeps L's keys (row 14).** `derive_filtered` output keys and answers equal L's. The record has no `fq21` key. Kills **M51** [M33b] (F re-keyed by any rewrite).
- **N2a `downstream_pb3_s16`, positive (rows 15, 17).** A bound lab-only zero-hit scroll is `downstream_pb3_s16`. It leaves the multiset before positional pairing. It aggregates as downstream. The V3 flag is labelled `pb3_s16`. A markup-only production row (`"</td>"`) qualifies. Kills **M52** [M34] (condition 3 back to `content_with_weight == ""`) and the renamed S16-3, AGG, V3-1, R6-a, F2-M.
- **N2b S16 variants (row 18).** Each variant fails: production answers a row with evidence text, a non-chunk row without content, or a point without payload; the lab answered points; narrower filter; dropped exclusion; second scroll; nothing answered; production-only. Kills **M53** [M34b] (`is_chunk_row` dropped from `unevidenced_row`), **M54** [M34c] (a payload-less point counted as qualifying), and the renamed **S16-1** (filter binding), **S16-2** (second scroll), **S16-4** (non-empty lab answer). Today `test_n7_variants_fail` kills these three.
- **N3 the PB-3 row (rows 9, 12, 13, 15, 16).**
  - (a) all conditions hold with exercised exclusions → `asserted_deviation`;
  - (b) R3 counted from P answers;
  - (c) a lab answer with an unevidenced payload → failed; a selected id without payload → failed; an old-run shape without the exclusion → failed;
  - (d) an XP body without the clause, or with a clause of a different id list → failed; an XL body with any change besides `exact` → failed;
  - (e) no exercised exclusion and no production unevidenced answer → `passed`;
  - (f) no T4 text query → `unexercised`;
  - (g) **negative:** a correct clause and a correct audit note, plus one other change elsewhere in the forwarded XP body → failed.

  Kills **M55** [M35] (R2 skipped), **M56** [M35b] (R2 by payload only), **M57** [M35c] (R4 skipped), **M58** [M35d] (R4 reads the audit note instead of recomputing from `transformed`; killed by (g)).
- **N4 data gates (rows 22-27).** Each stops the run:
  - (a) equal sets pass;
  - (b) a selected row with any one of the three vectors; `must_not has_vector dense` off by one;
  - (c) a new unevidenced row on one side / both sides; a selected row with evidence;
  - (d) N3 per failure kind on production, and on the lab;
  - (e) a per-phase `pb3` change is reported by `before_after`;
  - (f) a chunk row with a string `question_kwd`.

  Kills **M59** [M36] (vector check skipped), **M60** [M36b] (N3 retrieve skipped), **M61** [M36c] (evidence digest not compared), **M62** [M36d] (`"pb3"` dropped from the `before_after` key tuple; replaces DG4 and q1e3 G5's string), **M63** [M36e] (a side compared only by count, not by id set), **M77** (the non-list `question_kwd` stop skipped).
- **N5 gate (b) scope (rows 1, 3, 5-8, 19-21).**
  - (a) `text_dense` with the transform: an id difference fails; a score difference fails; a tie-run reorder passes only under `set`;
  - (b) `text_sparse` and vision rows unchanged in routing;
  - (c) `text_single[dense]` goes to `exact_drift`;
  - (d) **boundary rule:** a different membership inside the last tie run of two `limit`-point answers passes and records `boundary_tie_members`. Each of these fails: fewer than `limit` points on one side; a different last-run score; a different last-run start or length; a membership difference in an earlier run; the rule under `exact_tie_order = exact`.

  Kills **M64** [M37] (dense difference allowed), **M65** [M37b] (`text_sparse` gated), **M78** (the boundary rule without the `limit` check), **M79** (the boundary rule applied to any run, not only the last).
- **N7 the transform (rows 1-8).**
  - (a) appended to the leaf's own `must_not`, created when absent;
  - (b) production's recorded `key`/`request` equal `stage_request_key` and the lab's key; `transformed` holds the clause; lab entries untouched;
  - (c) every kb scope (one kb, three kbs, `match.value`, none, a kb without selected rows) gets the identical whole-selection clause;
  - (e) a fusion body touches only the dense prefetch node; S14 top level gets it;
  - (g) sparse, `text_lexical`, vision and meta collections, scroll and by-id routes untouched.

  Kills **M66** [M40] (transform on the lab side), **M67** [M40b] (before keying), **M68** [M40c] (top-level filter instead of the leaf filter), **M69** (`using` check dropped), **M70** (collection check dropped), **M71** (merged into R8's `has_id`), **M80** (the clause scoped to the leaf's kbs; killed by (c)'s one-kb case, whose clause would then miss the other datasets' ids). Plan M40d/M40h are moot (no kb scoping). Test class `Pb3ProxyTests` runs a real `Core` with a stub upstream (the `Fq19ReplayTests` pattern, `ts.Harness`).
- **N8 selection identity and predicate (rows 11, 28-30).**
  - (a) `q1e_prodbug`'s digests reproduce `textvectors_test.go`'s `payloadC1`-`C3` evidence sha256s and `testSelection` sha256 (cross-boundary golden; the Go test already pins the same constants);
  - (b) a self-digest mismatch or a schema error refuses in `data_gates`, `cmd_p3` and `ro serve`;
  - (c) `PB3_PREDICATE_DIGEST` equals `pb3_predicate_digest()` of the vendored file. An edit inside a predicate function, or inside `_TAG_RE`/the element sets, changes it. An edit to an unrelated function does not. A function reading a global outside the closure refuses;
  - (d) derive-selection writes the Q6 schema with correct digests and tags each change with its cause.

  Kills **M72** [M42] (`canonical` without `sort_keys`), **M73** [M42b] (evidence field order changed), **M74** [M42c] (self-digest not verified), **M81** (the digest omits `strip_markup` or the module globals), **M82** (the digest taken over the whole file; killed by the unrelated-edit case).
- **N9 cfg guards (rows 9-11).**
  - (a) `pb3: true` on a core without a selection is refused;
  - (b) `pb3` with `exact: false`, a non-record mode, or a non-qdrant class is refused;
  - (c) a sha256 mismatch at serve refuses;
  - (d) `cmd_p3`'s two mode JSONs: `pb3` only on `ro`.

  Kills **M75** [M43] (guard removed), **M76** [M43b] (`cmd_p3` sets `pb3` on the lab cfg).

### 4.2 Mutation scripts

- **`q1e3_prodbug_mutation_check.py` HOST.**
  - **Drop:** E-M10, E-M11, E-M12, E-M14, ROW21, V3-2, R5-M, DG1, DG2, DG3. Their code is deleted.
  - **Rewrite old/new strings** (same intent, new code):
    - E-M13 → M52;
    - S16-1, S16-2, S16-4 (now named against N2b) and S16-3, AGG, V3-1, R6-a, F2-M (N2a), all with `fq21_s16` → `pb3_s16` and `downstream_fq21_s16` → `downstream_pb3_s16`;
    - DG4 → M62.
  - **Add:** M50, M51, M53, M54, M55-M61, M63-M76 (minus M62, which is DG4), M77-M82, each naming its N-pin test.
  - **Keep:** FT1-FT4, SEED1/2, the P4 result mutants and the `lab`/`go` groups.
- **`q1e2_mutation_check.py` / `q1e2b_mutation_check.py` / `q1e3_mutation_check.py`.**
  - Drop the fixture FILES entry.
  - Add `vendor/common/string_utils.py` to FILES.
  - q1e2b B71, q1e3 G5 and q1e3 F2-13 get their string updates; add q1e3 F2-13b (§1.2).
- **`harness/q1e_mutation_check.py`.**
  - FILES add `harness/q1e_prodbug.py` and `vendor/common/string_utils.py`.
  - M15, M16, M21 are re-expressed against the new `_forward`/`transform` lines (§1.2).
  - Its baseline must still pass `ExactTransformTests`.
- **Baseline expectation.** Every script's unmutated run passes (the two current `DataGateTests` failures are gone). Every listed mutant is killed by its named test. `test_canonical` (StrEnum) and `test_canonical_index` (httpx) are environment-only baseline failures and are not counted.

## 5. Open questions (each with a proposed answer)

Decided since the first version: the whole-selection exclusion (main session); the boundary tie rule (operator, 2026-10-17); production N3 equality (observed, F-H10).

- **OQ1. `fq21b_measure.py` and its test.** H deletes `fq21_normalise`, which `fq21b_measure.load_bodies` and `test_fq21b_measure.py` use (F-H8). Step D still needs the script's selection (dry-run) before B. Options:
  - (A) reduce the script to selection only, now;
  - (B) make it self-contained: a private `_strip_retired_clause` for the three historical M1 bodies, reading the clause fixture that only it and its test still use; then delete the script, its test and the fixture in the step-B merge commit, when the selection is recorded and M can no longer run (F-H8), with `textvectors_test.go`'s comment repointed to `q1e_prodbug`. After that, re-selection goes through §2.3.

  **Proposed: (B).** It does not change the tool D is about to run. The deletion has a fixed trigger, and the measured evidence directories already hold the exact script copies that produced them.
- **OQ2. Promote `text_single[dense]` (S14) to gate (b)?** With the exclusion, its exact answer would equal the lab state, but that is a criteria change and S14 did not occur in F-H5. **Proposed: no.** It stays `exact_drift` with the exclusion applied. Revisit only if a case exercises S14.
- **OQ3. criteria_4.json (draft ruling).**
  - Amend keys `fq21` and `gate_b.boundary_tie` (never edit criteria_3), registered before the re-run R's first phase so no late-ruling path is needed. Draft:

    > "2026-10-xx operator: PB-3 is fixed in the lab at index time (remedy B, `<commit>`): chunk rows without evidence text carry no text similarity vectors; production keeps them until its fix. Gate (b) sends production every text_dense stage with the whole recorded selection (`<path>`, sha256 `<…>`) excluded by id inside each dense leaf's own filter, added by the read-only proxy after request keying; the PB-3 row recomputes every forwarded body from the stored bytes. S14 bodies receive the same exclusion and stay recorded drift; text_dense must be exactly equal; text_sparse stays recorded drift; its differences include the IDF effect of the removed vectors measured in step M (`<evidence path>`). Boundary rule (operator ruling 2026-10-17): a gate (b) stage whose two answers both hold `limit` points passes when the last run of equal scores has equal score, start and length on both sides and only ids inside that run differ; the differing ids are recorded as `boundary_tie_members`."
  - The driver's `CRITERIA["fq21"]` gets the same text, and `CRITERIA["gate_b"]` gains `boundary_tie: "last_run_at_limit"`, for future registrations.
