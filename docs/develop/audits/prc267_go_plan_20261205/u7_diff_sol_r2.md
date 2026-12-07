# U7 diff review, sol r2 (fix 666ee6021 on prc267/go; register 1546d7c06, 3c136012e on spike/go-qdrant-rc1)

Reviewer: codex gpt-6.2-sol (profile: default), Codex app 0.174.0, `codex exec -s read-only`, exit 0; rollout
~/.codex/sessions/2026/12/07/rollout-2026-12-07T06-19-26-01a24f28-3b95-7d63-9a53-fb1bfbffcd32.jsonl (model
gpt-6.2-sol, sandbox read-only). Trees afterwards (`git status --short`): worktree `.codegraph/`, `.serena/`, this
file and `u7_diff_astra.md` (header "astra, concurrency pass", mtime 06:24, written by the parallel astra pass, not
by this run, whose sandbox was read-only); main tree only its pre-existing `M AGENTS.md`. Every Codex finding
re-checked by the reviewer agent against the code; F5 added by the agent. Raw output: the scratch file
/tmp/claude-1000/s/585055948881/scratchpad/codex.out was shared with the parallel astra run and holds both
transcripts interleaved; this run's final report is its last section (from line 8326) and is the rollout's final
message. The `ERROR:` lines in it are quoted file text, not Codex errors.

## Impact checked
- `check_declared_journal` (vision_sidecar/harness/gen_fork_settings_golden.py:155), CodeGraph CLI `callers`: one
  caller, `Helper.case` (:1227), reached from `build` / `main`. It runs once per DECLARED_JOURNALS case after the
  lab-rule pass, refuses a case a lab rule already marks (:1222-1223), and `main` stops on an unconsumed declaration
  (`DECLARED_USED`, :2279-2286). `is_defaults_call`: only the checker. `git grep`: no method-value or alias use.
- Readers of the declared journals: Go `TestGolden`, `outputsEqual` (internal/forksettings/golden_test.go:276-301)
  compares the effect calls in strict order and the `get_parser_config` records as a sorted multiset
  (`splitDefaultsCalls`, :335-347); `docRecorder` (:427-505) records `reparse_blocked` in `CheckReset`, the reset in
  `Reset`, an argument-less write in `WriteParserConfig`, the plan-time defaults in `recordPlannedDefaults`.
- Go plan path of the declared cases: `planDocumentPatch` (internal/forksettings/document.go:529-555 merged write,
  pipeline reset, chunk method), `chunkMethodSteps` (:609-628), `dropEnrichmentTriggerOnReset`, `orderResetsFirst`
  (:470-483), `Precheck` / `Execute` (:360-411); served route `UpdateForkDocument` (internal/service/document/
  fork_document_update.go:120-200), `forkPatchEffects.WriteParserConfig` (:524-540, one `UpdateDocumentConfig`
  transaction per write), DAO `UpdateDocumentConfig` (internal/dao/fork_profile.go:359-398, returns without UPDATE at
  :386 `!write` and :394 unchanged JSON).
- Register reach (RC-541/542): Codex traced the dataset PUT `updateForkDatasetPass` → config merge
  (`flattenParserConfigExt`, callers `mergeParserConfig`, `CreateDatasetBlock`) → `decideForkVision`; the agent added
  the request validation in front of it (fork_routes.go:466 `validate.DatasetUpdate` → sidecar
  canonical_validate.py:261 → vendored `UpdateDatasetReq` / `ParserConfig(Base)`, `strict=True`,
  validation_utils.py:349-352, :530, `validate_typed_ext_fields` :662-670).

## Findings

### F1. RC-541's reach claim is false: the validator refuses a map-valued `vision_sparse_mode` in `ext`
- UNIT: register RC-541 (1546d7c06, text corrected in 3c136012e). VERDICT: defect (register text). Severity: Low.
  VERIFIED.
- REASON: the entry says "no admission refuses the sparse mode while vision is off" and the validator "admits the
  value (read from the code)". `ParserConfig.validate_typed_ext_fields` re-validates every typed key inside `ext`
  against the model (`cls.model_validate(typed)`), and `vision_sparse_mode` is
  `Literal["off","bm25","sentence_transformers","fastembed","minicoil"]` on a `strict=True` model, so a dict value is
  refused at the request stage, before Go flattens `ext`.
- EVIDENCE: vendor api/utils/validation_utils.py:597 (Literal), :641 (`ext: dict`), :662-670 (typed-ext check),
  :349-352 (`Base`, `strict=True`), :530 (`ParserConfig(Base)`); Go PUT validates first:
  internal/service/dataset/fork_routes.go:466 (`validate.DatasetUpdate`) → vision_sidecar/canonical_validate.py:261.
  Agent probe (host pydantic, same field annotation): `{'vision_sparse_mode': {'b': 1}}` REFUSED.
- This overturns sol r1's reach for the S2 text (u7_diff_sol_r1.md, adopted in RC-541): the U7 record's probe ran
  the Go side only with `fakeValidator` (u7_implementation.md:111-127, which says so) and inferred admission from
  `ext: dict`. The same holds for `vision_sparse_model_id` (`str | None`, validation_utils.py:598), so the whole S2
  pair is typed. The generator already treats the typed-ext check as live (`typed_ext_refusal`,
  gen_fork_settings_golden.py:1238, F-SET-2).
- SCOPE: register RC-541 text and the "Known gap" paragraph of u7_implementation.md:111-127 (reach: route input refused; remaining reach is a stored non-string value from an
  import/restore or a non-validated writer, if any; the class likely drops from C to D or "latent"). No code change.

### F2. RC-542's two route scenarios are refused by the same validator
- UNIT: register RC-542 (3c136012e). VERDICT: defect (register text). Severity: Low. VERIFIED.
- REASON: `vision_retrieval_id` is `str | None` on the strict model and the typed-ext check re-validates it inside
  `ext`, so `true`, `1` and `{"a": "x"}` are refused at the request stage on both the fork route and the Go route.
  The comparison difference (`pyEqual` per key + `pyvalue.Str` vs prod's `str()`) is real for raw config values, but
  the entry's "both only reachable through `parser_config.ext`" reach and its client trigger do not hold; only the
  string `"map[a:x]"` passes, and its object twin cannot be submitted.
- EVIDENCE: validation_utils.py:593 (`vision_retrieval_id: Annotated[str | None, ...]`), :662-670, :349-352;
  vendor api/apps/restful_apis/dataset_api.py:309 (fork route validates with `UpdateDatasetReq`);
  fork_routes.go:466 / canonical_validate.py:261 (Go route). Agent probe: `1`, `True`, `{'a': 'x'}` all REFUSED.
  Go gate as cited: internal/service/dataset/fork_vision_settings.go:172-176; `pyEqual` treats bool as a number
  (internal/forksettings/pyvalue.go:21-27, :93-97, so `true == 1`), `pyvalue.Str` falls back to `fmt.Sprint` for a
  plain map (internal/pyvalue/repr.go Repr, default branch); the raw-value difference is therefore real. This also
  overturns sol r1 F1's reach.
- SCOPE: register RC-542 text only (reach reduced to a stored non-string `vision_retrieval_id` from a non-validated
  path; class and trigger to match). No code change.

### F3. RC-543's first fix proposal would drop the method defaults of a valid PATCH
- UNIT: register RC-543 (3c136012e). VERDICT: defect (register text, proposal). Severity: Low. VERIFIED.
- REASON: proposal 1 ("take defaults-only from the route's own `config_patch`, not from an empty merged config"):
  `config_patch = bool(update_doc_req.parser_config or ...)` is true for a present `parser_config: {}` (a model
  object), so a `{"chunk_method": "book", "parser_config": {}}` switch over a stored `{}` would no longer write the
  method defaults, which the fork and Go both write today (this is RC-540's own golden case). Proposal 2 (keep the
  route's `remove_keys` when the defaults are merged) keeps that behaviour, because `update_parser_config` removes
  the keys after the merge.
- EVIDENCE: vendor api/apps/restful_apis/document_api.py:366 (`config_patch`), document_api_service.py:119-126
  (`defaults_only`, the `remove_keys` replacement at :126); the golden's fork calls for that case are
  `[reparse_blocked, get_parser_config, reset_document_for_reparse, DocumentService.update_parser_config]`
  (vision_sidecar/testdata/fork_settings_golden.json, case "stored config empty, method switch with an empty
  parser_config"; generator :139-141, :2244): the fork writes the defaults today.
- SCOPE: register RC-543 "Production fix (proposal)" text: drop proposal 1 or narrow it, keep proposal 2.

### F4. RC-540's cost applies to the served route only for the chunk-method case
- UNIT: register RC-540 (3c136012e cost wording). VERDICT: imprecise text. Severity: Low. VERIFIED.
- REASON: the cost wording ("one extra locked read per such PATCH") is correct for an executed empty-merge write
  (one `UpdateDocumentConfig` transaction per write; `ApplyConfigWrite` returns `write=false` for an empty Config
  without RemoveKeys, DAO returns at :386, no UPDATE). But the measured `{"pipeline_id": "p1", "parser_config": {}}`
  case never executes on the served route: a non-empty `pipeline_id` is refused before `Execute`. It is a planner
  fixture; the served instances are the chunk-method case and `pipeline_id: ""`.
- EVIDENCE: internal/service/document/fork_document_update.go:150-152 (refusal), :524-540 (one DAO call per write);
  internal/forksettings/parser_config.go:407-428 (`ApplyConfigWrite` early return); internal/dao/fork_profile.go:386.
- SCOPE: register RC-540 text (qualify the p1 case as planner-only). No code change.

### F5. RC-543 understates its reach: a same-method chunk-method PATCH loses the reset key too (agent finding)
- UNIT: register RC-543 (3c136012e). VERDICT: imprecise text (scope understated). Severity: Low. VERIFIED by code
  trace (not run).
- REASON: the entry describes only the method switch ("the reset carries the reset key back"). With the same method
  on a non-pipeline document, `reparse_needed` is false, `update_chunk_method` overwrites `req["parser_config"]` in
  place with `deep_merge(defaults, flatten(doc.parser_config))` (stored key included) and defers that write with
  `remove_keys=None`; the route then writes that config with the reset keys removed, and the deferred defaults write
  re-adds the key. The request's reset is lost without a reset. Go plans [merged write with RemoveKeys, defaults
  write] each against the locked row, so Go removes the key (as the entry says for the switch).
- EVIDENCE: vendor document_api.py:347-352 (`reparse_needed`), :376-380 (helper call, `deferred_defaults`),
  :405-418 (route write, then the deferred write); document_api_service.py:119-126, :140-142 (deferral);
  internal/forksettings/document.go:529-555, :609-628.
- SCOPE: register RC-543 text (Where/trigger: both the switch and the same-method path; proposal 2 covers both).

### Citation nits (bundle; register text only, Low)
- RC-543 cites document_api_service.py:118-125; the `remove_keys` replacement it describes is :126 (also Codex).
- RC-538 cites :119-143 for the helper; the helper is :94-145 and the `carry_config=True` default is on :94.
- RC-539 "returns at document_api.py:353": :353 is the condition, the return of the refusal is on the same statement
  (walrus `if ... : return error`); acceptable, noted only.
- RC-541 cites parser_config.go:280-290; `flattenParserConfigExt` is :284-308 (the cited range holds its comment and
  the `ext` flatten, which is the part the claim needs). Acceptable.

## Verified clean
- F2 fix (scope 1). Agent probe of `check_declared_journal` at 666ee6021 and at 666ee6021^ (functions extracted with
  `ast`, no generator run), fork `[W, reparse_blocked, reset]`:
  - journal `[reparse_blocked, W, reset, W]` and `[reparse_blocked, reset, W, W]` (fork write moved): old PASS,
    new STOP; the fix bites.
  - fork `[get_parser_config, reparse_blocked, reset, W]`: reordered non-write effects STOP; extra non-write call
    STOP; changed defaults multiset STOP; no extra write STOP; extra write carrying arguments STOP.
  - an extra argument-less write before the fork's (journal `[W, reparse_blocked, reset, W]` for a fork whose write
    is last) PASS: indistinguishable from the fork's write staying in place; this is the recorded residual
    (argument-less write records), not a defect. Two extra writes PASS (the kind fixes no count) and a moved
    `get_parser_config` PASS (multiset by design); Go's `outputsEqual` also compares defaults as a multiset and
    effects in strict order against the declared journal, so neither hides a Go difference.
  - Greedy `iter` matching is a correct ordered-subsequence test (earliest match leaves the longest suffix). With the
    non-write projections equal and the subsequence embedding, every left-over journal call is the exact
    argument-less write record.
  - "pure call": `effects == fork_effects` with `journal != fork_calls` still means only `get_parser_config` records
    differ; unchanged by the fix and correct.
- Both DECLARED_JOURNALS entries pass: the agent fed the golden's own fork `output.calls` and `lab_output.calls` of
  the three declared cases (fork_settings_golden.json) to the checker at 666ee6021: all PASS; Codex regenerated all
  839 cases in memory, byte-equal. Golden deviation counts: RC-333 4, RC-538 2, RC-539 1, RC-540 2. The journals
  are Go's: RC-539 `[get_parser_config book, reparse_blocked refused]` (plan-time defaults in
  `recordPlannedDefaults`, then `Precheck`); RC-540 book switch `[get_parser_config book, reparse_blocked,
  reset(book, ""), W, W]` (merged write and enrichment step planned at :529-555, enrichment dropped on reset,
  `orderResetsFirst` puts the reset first, then merged write, then defaults write); RC-540 pipeline
  `[reparse_blocked, reset(p1), W]`. The empty merged write changes nothing (`ApplyConfigWrite` early return).
- RC-538: text and the 256 vs 1024 measurement hold (Codex reproduced); the route passes `remove_keys` and
  `carry_config` explicitly (document_api.py:379-380). `codegraph callers update_chunk_method`: `update_document`
  (document_api.py:379) and the vendored unit test test_settings_prodbug_fixes.py:668 only; outside the vendor tree
  only the generator (`git grep`). The default-argument path has no route caller; RC-543's "no lab caller" holds
  (the generator is the golden, not a runtime caller).
- RC-539: holds (refusal at document_api.py:353-354 before the helper; Go computes defaults at plan time).
- RC-540 cost wording for executed writes (see F4 for the p1 qualifier).
- RC-543 diagnosis for the method switch and lab class D (Go removes the key; the vendored helper has no lab caller
  on the Go PATCH route).
- RC-333 lab-fix note: `VisionChangeDecision` in a7a2ba412 refuses the stage raise with current points whatever the
  schema; pins B8 (internal/service/dataset/fork_vision_stage_test.go:29) and B23 (internal/forksettings/
  vision_test.go:168) exist (pin bodies not re-read); `stripProvider` deleted in d4da7a894 (U7-G), per `git log -S`.
- No regression in the generator: the golden is unchanged by the fix (e5c12dd0, per the lead; Codex regenerated
  byte-equal).

## Tests touched
None by this review. The fix touches only the generator's declaration check; no Go or sidecar test changed.

## Verdict
SHIP WITH FIXES (register text only). The F2 fix is correct and can ship as is. Correct RC-541 and RC-542 reach
(F1, F2), RC-543's proposal and scope (F3, F5), RC-540's p1 qualifier (F4) and the RC-543 citation.

## Remaining risk (round 2 of 2)
- F1, F2 (RC-541/542 reach): not regressions of U7 code; they are register text written at U7 (commit 2 probe /
  sol r1). The underlying Go comparison/repr differences are pre-existing-in-kind and now appear unreachable through
  the validated routes; residual reach is only a stored non-string value from a non-validated writer.
- F3, F5 (RC-543): pre-existing fork defect (prod), text only; lab unaffected (Go removes the key).
- F4 (RC-540): pre-existing Go behaviour, text only.
- Check residual (known, recorded): argument-less write records make an extra write before the fork's write
  indistinguishable from a moved fork write; Go's strict-order comparison against the declared journal bounds it.
  Not a regression.
