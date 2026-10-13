# Review: Gate Q1-e3 plan v2.1 (`q1e3_plan_v2_1.md`), 2026-10-13

Scope: narrow re-review of `q1e3_plan_v2_1.md` (amending `q1e3_plan.md` and `q1e3_plan_v2.md`) against
`review_q1e3_plan_v2.md` (N1–N12 and its Part 1 partials), at HEAD `8d5cdf1d3` (branch `spike/go-qdrant-rc1`).
Read-only: no docker command, nothing against the lab or production. Store facts below come from the retained
Q1-e2b stores under `.runtime/q1e/stores` (host file reads).

Reviewer: codex gpt-6.1-sol (profile: default), exit 0, tree unchanged afterwards. Codex's verdict was REWORK. Every
Codex claim below was checked against the cited file:line. The main session's own reading adds findings R5–R14 and
the anchor/vacuous half of R1. The verdict here (ACCEPT-WITH-FIXES) differs from Codex's; the reason is in the
Verdict section.

Checked against:
- `internal/forkquery/{gateway.go,shapes.go,registry.go}`, `internal/forkquery/route/{route.go,models.go}`;
- `internal/forkquery/labdata/{export.go,statements.go,importer.go}`;
- `vision_sidecar/harness/{q1e_common.py,q1e_qdrant_proxy.py,q1e_driver.py,q1e_lab_window.py}`;
- vendored fork: `rag/nlp/search.py` (`_vision_collection_names` :214-230, `_expand_visual_neighbors` :620-706,
  retrieval tail :2660-2722), `rag/utils/qdrant_conn.py` (:672-756, :1159-1326),
  `api/db/joint_services/tenant_model_service.py` (:466-720).

Severity (same as before): blocker = the run or report cannot be produced soundly; major = unsound conclusion or a
predictable failure; minor = a plan-text gap. Each new finding is marked **MUST-FIX (plan text before code)** or
**SETTLE (implementer, with a recorded measurement or decision)**.

## Part 1: prior findings

| # | prior finding | status | reason |
|---|---|---|---|
| N1 | blocker: F-Q-16 conditions 3/4 | **resolved** | The `LF` filtered replay plus a full P4 gate replaces the output subtraction (v2.1:13-21). Verified implementable: see focus 1. Remaining specification gaps are R5/R6. |
| N2 | blocker: P4 replay miss; P2 fails by design | **partial** | `LF` removes the P4 `/score` replay miss (production's rerank body then equals the lab's `M` entry). The P2 `fq16_consequence` rule (v2.1:34-36) does not establish that F-Q-16 caused the difference, and it is anchored on the response-level row label: R1. |
| N3 | major: read side, two naming schemes | **resolved** | One scheme (`<kind><LABEL>.<run>`, the `prod-rerun` one), per-kind `(run, label)` read map, labelled window precondition. The new `LF` kind introduces a name collision (R3), and one mutant is inverted (R4). |
| N4 | major: blocks across windows | resolved | Blocks keyed `(run, label, cases)`, one authoritative block per case, "unexercised in every run", one proof pair per run. |
| N5 | major: exclusion misses doc_id-less points; placement | resolved | Point ids, `has_id`, appended to every filter-bearing node, never replacing. Pins in R8. |
| N6 | major: pre-window timing | resolved | Helper in the api's network namespace on `qdrant-go:6333` (the api's default networks include `ragflow-go-lab_qdrant-go-private`, `q1e_lab_window.py:66`), `exact=true` in the body, `timeout 900`. Minor: R13. |
| N7 | minor: visual-graph knobs | resolved | Step 0 item 3 now names both knobs, plus `vision_retrieval_id`, sparse mode/model and `api_base`. |
| N8 | minor: TCM dialog rationale | resolved | Recorded as a free choice; `chunk_api.py:541`/`route.go:530` resolve against `kb.tenant_id`. |
| N9 | minor: SPLADE/token-sparse comparison | resolved | Per file over the lab copy's list, `refs/main` snapshot, library versions recorded. |
| N10 | minor: literal rows | resolved | Legacy ref derived from `cases.json`; usage expected 0 (the provider-instance config has no `id`, `tenant_model_service.py:584-608`); `needs_key` re-targeted to instance `29103927…`. |
| N11 | major: window code changes | resolved, with pins | Code paths listed, extras mirrored, `default` guard. The production lookup's mechanism and the profile field: R9. |
| N12 | minor: manifest count | resolved | 91 in total; per-dataset split recorded in step 0 item 1. |
| P9 | partial: re-snapshot | **not resolved** | Tools and fields are named, but the named comparison target cannot supply most of the fields: R2. |
| P12 | partial: criteria | partial | Rerank-transcript and probe-determinism gates added; the F-Q-16 rule they carry needs R1. |
| P14 | partial: evidence | resolved | `compare/<gate>.json` split, else `{sha256, size, .runtime path}`. Threshold conflict: R14. |
| P15 | partial: aggregation | resolved | As N4. |
| P16 | partial: `document_ids` page 1 | resolved, with a pin | ≥1 chunk at threshold 0.2 with a recorded fallback. Where the check runs before P1: R12. |

## Part 2: the six focus questions

### Focus 1: F-Q-16 `LF`
1. **The S25 call is identifiable in L.** `get_points_payloads` (`qdrant_conn.py:1297-1326`) issues
   `client.retrieve(collection, ids, with_payload=True, with_vectors=False)`, i.e. `POST /collections/<c>/points`
   with `{"ids": [...], "with_payload": true, "with_vector": false}`, once per collection of
   `_vision_collection_names` that exists and while ids remain. The only other by-id call on this path is S17
   (`get`, `qdrant_conn.py:1166-1177`): the same REST route on the **text** collection, one id, `with_vector:
   ["dense"]`. The gateway separates them by collection kind, not by route: `gateway.go:195-218` sends a vision
   `POST /points` to `serveNeighbours` (after `checkNeighbourFetch`, `shapes.go:788-809`) and a text one to
   `serveChecked` with `documents=true`. The q1e-lab-proxy sits behind the gateway and records only admitted
   requests with the gateway's path, so in L every `POST /collections/<…>_vision/points` entry is an S25 call.
2. **The gateway filters only S25.** Under `e.docs != nil` (set exactly from the request's `document_ids`,
   `registry.go:197-207`, `route.go:635`), `serveNeighbours` drops points of other documents
   (`gateway.go:355-377`). S17 and every scroll (S21 and the rest) refuse the whole request on an out-of-subset
   point (`serveChecked` → `checkPoints`, `shapes.go:833-861`); they never filter. S24 (the relation scroll) is
   admitted under `document_ids` when every figure name's document is in the subset (`shapes.go:310-353`); the
   names are built from the vision candidates, which the vision query already restricts to `document_ids`, so S24
   is admitted and its answer is unfiltered (`gateway.go:447-450`, `documents=false`). F-Q-16 is therefore
   exercisable, and `LF` needs no S24 change.
3. **The replay key is unchanged.** `request_key` hashes endpoint, method, path, query and the canonical request
   body (`q1e_common.py:106-108`, `:470-473`); the response is not keyed. Replay hands out `entry["response"]`
   (`:521-529`) in recorded order per key, so `LF` may rewrite `response`/`response_b64` and must keep `key`,
   `seq`, `occurrence`, `status`, `content_type` and entry order.
4. **Production replaying `LF` sees exactly the worker's parsed inputs**, including the multi-collection loop: in
   the lab a dropped id stays in `remaining`, so the fork probes the next collection (`exists`, then a by-id POST
   only if the collection exists). Those requests are in L because the lab made them, and production replaying the
   filtered answer makes the same ones. Byte equality with the gateway's re-marshalled envelope is neither possible
   nor needed (no consumer compares S25 response bytes; `answer_result` parses). Full P4 equality stays the proof.

### Focus 2: the row table and `fq16_consequence`
The witness categories work for reporting. The P2 rule can both mask and wrongly fail: R1. "Response" has to
include `doc_aggs` and `total`, which the fork computes over the whole fused list (`search.py:2681-2716`). A
neighbour fused off the page can still appear in `doc_aggs`, so "vacuous" is narrower than the plan suggests
(Codex, verified).

### Focus 3: `has_id` placement, gates (b)/(c)
Correct for the structures the fork emits. The vision body carries `filter=query_filter` only on stage-1 nodes
(`qdrant_conn.py:701`, `:720` innermost global prefetch in the 3-stage cascade, `:730`, `:740` sparse sibling); the
top level has none (`:746-756`). `promote`/`top_with` (driver `:1476-1494`) keep the nested filters, so "every
filter-bearing node at any depth" lands the clause where the fork's own scope sits. With the same clause on both
sides, (b) remains a data-equivalence check, and the R9 `exact` walk (`q1e_qdrant_proxy.py:73-91`) still covers
every node. Pins: R8.

### Focus 4: reranker mirroring
`buildConfig` (`models.go:149-190`) reads instance `base_url`; model `max_tokens` (a truthy int, else the
catalog); `runtime_model_name` model extra then instance extra; `profile` model extra then instance extra. The
plan's list matches. The fork's lookup (`resolve_model_config` → `get_model_config_from_provider_instance`,
`tenant_model_service.py:515-608`, with `_resolve_instance_for_model` :492-512) has no writes (the inserts in that
file are in the `ensure_*_from_env` helpers, :282-410). It is read-only computable, but the config it returns
carries no row ids: R9.

### Focus 5: labels, `STORE_ID`, `blocks.json`
`<kind><LABEL>.<run>` passes `STORE_ID` (`q1e_common.py:74-75`) and is what `cmd_prod_rerun` already validates
(driver `:1432-1433`). The retained stores already use F-prefixed labels (`PFX1`…`PFX5`, `RFX3`, `T4HFX3`), which
makes the `L`/`LF` collision concrete: R3. Reads that are still hard-coded unlabelled and must come from the
index: `p2_modes` (`M.`), `p4_modes` (`L.`, `M.`, and the `P.<run>/startup` fallback), `cmd_prod_rerun` reads,
`compare` (`L.`, `P.`, `T4*.`, `XL./XP.`, `M.`), and the window's store-existence check (`q1e_lab_window.py:613-615`).
The plan covers these with "every phase takes its read targets from the index". The P4 startup fallback is not a
case, so the index needs a per-run entry for it: R6.

### Focus 6: what else stops the run or the report
R2 (the re-snapshot baseline) stops the run as written, and R6 (one read store per P4 phase) stops P4 unless `LF`
is a full store. Everything else is in the findings.

## Part 3: new findings

### R1. blocker, MUST-FIX: P2 `fq16_consequence` neither proves causation nor anchors on the input (N2 partial)
- **Problem.**
  - *Masking (Codex F1, verified).* The rule waives every post-S25 rerank-transcript/body difference once P4-`LF`
    passes and the row is `asserted_deviation`. P4 replays lab-derived `LF`, never P2's live production answers
    (`p4_modes`, driver `:1372-1379`), so it proves code equivalence on the lab's inputs only. Scenario: P2's live
    S25 answer has a legitimate out-of-subset neighbour **and** an in-subset neighbour whose payload differs from
    the lab's. The row asserts, P4 passes on `LF`, and the unrelated rerank-body difference is waived.
  - *Asserted row too loose.* Condition (3) accepts **any** out-of-subset `doc_id` in production's response, so a
    production document-filter leak unrelated to S25 would satisfy it.
  - *Wrong anchor.* The rule fires only on `asserted_deviation`. A case where production appended neighbours that
    reached the rerank window but not the response (for example, dropped after rerank) is `vacuous`. Its rerank
    body still differs, so it fails by design: the N2 shape again, narrower because `doc_aggs` covers the fused
    list.
- **Fix (criteria text, before `criteria.json`).** Per `document_ids` case:
  1. *Dropped set* `X` = the points of L's S25 answers (vision `POST …/points`, 200) whose `doc_id` ∉ the case's
     `document_ids`, i.e. exactly what `LF` removed.
  2. *Applicability* (replaces "row is asserted"): `X` non-empty; P4-`LF` passed in full; every P2 S25 exchange
     equals L's in request body **and** answer result (`answer_result`), so production's neighbours are the
     recorded ones; every pre-S25 gated exchange is judged by the existing gate (a) rules, never by this one.
  3. *Per differing post-S25 pair*: `fq16_consequence` only if every production-only value derives from `X` (point
     id, chunk id, `doc_id`, payload text of an `X` point) and the lab-only values are a displacement. The
     displacement test depends on the body type:
     - the rerank `/score` body (ordered documents): the lab-only documents are a suffix of the lab's list, cut by
       the same window;
     - the Qdrant `match.any` bodies (unordered id lists, hence `sorted_any` in the driver): a set test. The
       production-only ids are ⊆ the chunk ids derived from `X`. The lab-only ids are in-subset, present in both
       sides' preceding answers, and |lab-only| ≤ |production-only|.

     Otherwise the existing attribution applies, and the pair fails if it is not `downstream`. The exact
     displacement test is SETTLE, pinned by the mutants in item 5.
  - *Consequence of item 2, to state in the plan.* If live vision answers differ between sides, P2's S25 bodies
    differ and this rule does not apply. Those `document_ids` P2 rows fall to the existing gate (a) attribution
    (`downstream` or `failed`), and F-Q-16 is then proven by P4-`LF` alone. Such rows are not F-Q-16 findings.
  4. *Row (3)* becomes: production's response (chunks, `doc_aggs`) holds at least one `doc_id` from `X`'s
     documents, and **no** out-of-subset `doc_id` outside them (any other one is `failed`).
  5. *Mutants:* a valid witness plus an unrelated payload difference (must fail); an out-of-subset `doc_id` not in
     `X` (must fail); a `vacuous` case with a differing rerank body that derives from `X` (must classify);
     displacement of a non-suffix item (must fail).

### R2. blocker, MUST-FIX: the re-snapshot target lacks most of the named fields (P9) — Codex F2, verified
- **Problem.** v2.1:131-134 compares against `manifest.snapshot_after`:
  - per document `update_time`, `chunk_num`, `token_num` and `progress`;
  - per dataset `doc_num`, `chunk_num` and `token_num`;
  - the active-task count.

  But the export's `DocState` holds only `run`, `progress`, `chunk_num` and `update_time` (`export.go:45-51`;
  SELECT `statements.go:31`). `DatasetState` is a per-column sha256 digest that **excludes** `doc_num`,
  `chunk_num`, `token_num`, `update_time` and `update_date` (`export.go:53-67`). The import also recomputes the lab
  counters from the copied documents (`importer.go:628-640`), so production's dataset counters are not the lab's
  expectation. A strict comparison aborts on the missing fields; a lenient one silently skips the promised checks.
- **Fix.**
  - Against `snapshot_after`, production side: compare what it holds (`DocState` fields, the `DatasetState`
    digests, `ActiveTasks`, `dataset_tasks`, `visual_graph_sources`).
  - Document `token_num` and the dataset counters: compare before against after each phase, per side, with no
    manifest target. For the lab, also check them once against the import's recomputation.
  - State the active-task query per side.

### R3. major, MUST-FIX: store names are not injective once `LF` exists — Codex F3, verified
- **Problem.** `L` with label `F` gives `LF.<run>`, which is also `LF` with the empty label. Likewise `L` with
  label `FX1` and `LF` with label `X1` both give `LFX1.<run>`. Both names pass `STORE_ID`, and labels starting
  with F are already in use (`PFX1`, `RFX3`, `T4HFX3`). `blocks.json` cannot tell two `(kind, label)` pairs apart
  when they name one directory. `stores_absent`, exclusive writes and the sha256 index key on the name, so the
  result is a refused write or a read of the wrong store.
- **Fix.** Name the derived kind with a first letter no other kind starts with (e.g. `F<LABEL>.<run>`), or reserve
  `F` as a label initial for `L`. Then add an index preflight that resolves every read and write name and refuses
  aliases. Mutant: `L` labelled `F…` against `LF`.

### R4. minor, SETTLE: an inverted mutant — Codex F4, verified
v2.1:55 requires a retried P2 to read the original P1 `M`; v2.1:65 lists "a retried P2 reading the original M" as a
mutant. The mutant must be "a retried P2 reading `M` under its own label". Separately, pin that reading P1's `M`
passes.

### R5. major, MUST-FIX (one sentence): name the S25 discriminator and the gateway's other checks
- **Problem.** "`points` POST by id, the call `get_points_payloads` makes" also describes S17 by route. The plan
  does not name the discriminator, or what `LF` does where the gateway would not have filtered.
- **Fix.** State the rules:
  - `LF` touches exactly `POST /collections/<name>/points` where `<name>` ends in `_vision`
    (`registry.go:209-216`, `gateway.go:198`), status 200;
  - a non-200 entry is copied unchanged (`gateway.go:335-337`);
  - a point without a string `kb_id`, or with a `kb_id` outside the case's datasets, fails the derivation, as
    `checkPoints` refuses it (`shapes.go:843-849`);
  - the derivation is valid only for a lab case with zero gateway refusals.

  Add a mutant: an S17 entry is altered.

### R6. major, SETTLE: P4 production reads one store for the whole phase
- **Problem.** `prod_harness_phase` builds one `Phase` with one mode dict, and modes change only while no window is
  open (`q1e_common.py` control `PUT /_q1e/mode`; driver `:1323-1352`, `:1627-1650`). An `LF` derived only for
  `document_ids` cases cannot be read in the same P4 pass as L for the other cases. The P4 startup fallback reads
  `P.<run>/startup` unlabelled (`p4_modes` `:1373`).
- **Fix.** Derive `LF` for **every** case of the run, copying non-`document_ids` cases byte for byte (recorded as
  identity), and point P4 production and `prod-rerun p4` at it. Give `blocks.json` a per-run entry for the startup
  fallback's P store.

### R7. minor, SETTLE: the deviation table has no `failed` outcome
Add `failed` for these cases:
- (1) holds but the lab response has an out-of-subset `doc_id`;
- P2's S25 exchanges differ from L's;
- R1's out-of-subset `doc_id` is not in `X`.

Today these fall through the three outcomes.

### R8. minor, SETTLE: `has_id` pins
- Use the Qdrant point id: the record `id`, as `_to_qdrant_point_id` produces it. Do not use payload `id`, the
  16-hex chunk id the scroll filters show.
- Use the union of both sides' recorded ids.
- Create `must_not` when the filter has none.
- Add the clause before `stage_request_key` (driver `:2173-2175`) keys the stage, so both proxies and `gate_bc`
  key the same body.
- A body with no filter-bearing node at all (the bare MaxSim body, `qdrant_conn.py:746-756` with an empty
  stage-1) gets no exclusion under the plan's rule. Either step 0 item 3 predicts it absent, or such a body gets a
  top-level `filter` carrying only the clause, recorded.
- Record the clause size per dataset; TCM vision has 49,996 points per side.

### R9. minor, SETTLE: production reranker lookup mechanism; `profile` in the check
- **Mechanism.** `get_model_config_from_provider_instance` returns a config without ids, so its output cannot show
  that it "lands on `2c38846c…`/`29103927…`". Use `resolve_model_id` (`tenant_model_service.py:678-703`, the same
  provider → `_resolve_instance_for_model` → model lookups) for the model id, and that row's `instance_id` for the
  instance. Run it in the guarded production harness process, or as SELECTs that mirror the three lookups with an
  exactly-one-row assertion. `tenant_model_instance` has no unique (provider, name) index. Record whether the
  single-active `default` fallback fired.
- **`profile`.** `served_rerank` and `RERANK_FIELDS` (`q1e_lab_window.py:166-176`, `:74`) omit `profile`, which
  the plan mirrors. Add it to the served config and to the equality check.

### R10. minor, SETTLE: pin the legacy vision collection's absence
In the lab, a dropped id makes the fork probe the legacy tenant-wide `ragflow_<tenant>_vision`
(`search.py:225-229`, `qdrant_conn.py:1306-1325`). Production live does not. The Q1-e2b stores show it absent on
both sides (`L.r20261012t142057`, `P.r20261012t142057`: `exists:false`), so this costs only a lab-only `GET
…/exists`. That GET shows as a V3 `count` flag (`v3_flags`, driver `:2151-2160`); label it as an F-Q-16
consequence. If the collection existed, an extra lab-only by-id POST at S25 would fall outside R1. Record its
absence in step 0 item 3.

### R11. minor, SETTLE: S25 `LF` filtering is parsed-level
Re-serialization is fine (the fork parses, and the gateway itself re-marshals with Go `encoding/json`). The
mutant "`LF` alters a non-S25 entry" must compare raw bytes for non-S25 entries and parsed results for S25 ones.

### R12. minor, SETTLE: where the P16 "≥1 chunk" check runs
It needs a retrieval before P1. State it as a lab API call outside the window, recorded, never production, with
the subset fixed before P1. If a later P1 case still returns 0, the block is re-run under a new label.

### R13. minor, SETTLE: N6 body structure
Psychology's recorded stage-3 body is retargeted to TCM. Its structure (3-stage cascade or not, the global
prefetch k, the sparse sibling) must follow TCM's step-0 item 3 settings, not Psychology's. Otherwise the timing
measures a different query shape.

### R14. minor, SETTLE: evidence size threshold
`q1e3_plan_v2.md` minor 14 commits files under 1 MB in full; v2.1 commits `compare/<gate>.json` under 5 MB. State
which threshold applies to which files.

## Verified clean
- S25 is identifiable as `POST /collections/<…>_vision/points` in L; only S25 is filtered by the gateway; S24 is
  admitted under `document_ids` and needs no `LF` change (focus 1).
- The replay key is request-only; response-only filtering keeps every key and the in-order replay (focus 1).
- `LF` reproduces the worker's parsed Qdrant inputs, including the collection loop, so P4's `/score` body equals
  the lab's `M` entry (N2's replay miss is fixed).
- `has_id` placement matches the fork's filter placement in every emitted structure (focus 3).
- `buildConfig`'s keys match the mirroring list; the fork's resolution path has no writes (focus 4).
- `<kind><LABEL>.<run>` passes `STORE_ID` and equals the `prod-rerun` convention (focus 5).

## Tests touched
None. This is a plan review, with no code under review.

## Verdict
**ACCEPT-WITH-FIXES.** Codex returned REWORK on R1 and R2. Both are verified, but their fixes are specified above
and bounded:
- R2 is plan text;
- R1 adds compare-side logic (dropped-set tracing and a per-pair derivation test, pinned by mutants) on top of the
  `LF` store already accepted, without changing the run design.

Another full review round is therefore not needed if the plan adopts them as written.
- **Before any code, in a short v2.2 amendment:**
  - R1: the P2 rule (dropped set `X`, input anchor, per-pair derivation, tightened row (3), mutants), into
    `criteria.json` before P1;
  - R2: the re-snapshot targets per field and side;
  - R3: an injective store namespace;
  - R5: the S25 discriminator and the gateway checks `LF` mirrors.

  If R1 is adopted in a different shape, re-review that section alone.
- **The implementer settles and records:** R4, R6 (full-run `LF`, the startup fallback entry), R7-R14 and the
  step 0 measurements. None needs a further plan round.
