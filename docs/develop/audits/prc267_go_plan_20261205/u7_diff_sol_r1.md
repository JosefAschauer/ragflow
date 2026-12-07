# U7 diff review, sol r1 (commits a7a2ba412, d4da7a894 on prc267/go; register 1546d7c06)

Reviewer: codex gpt-6.2-sol (profile: default), Codex app 0.174.0, read-only sandbox; tree unchanged afterwards
(`git status --short`: only `.codegraph/`, `.serena/`). Every finding below re-checked by the agent against the code;
severities recalibrated where the evidence supports less than Codex claimed. Raw Codex output:
/tmp/claude-1000/s/147230340194/scratchpad/codex_u7_r1.out (final report from line 12080).

## Impact checked
- CodeGraph initialized in the worktree. Codex traced `VisionChangeDecision`, `VisionSchemaInputsOf`,
  `VisionChangeInert`, `countForkVisionPoints`, `planForkVision`, `applyInTx` (generation CAS), `decideForkVision`,
  `PlanVisionGuard`, the deleted `PlanVisionStoreSteps` / `VisionStorePlan` / `stripProvider` (git grep at 7291cb22c
  and d4da7a894 for residual references and method values: none), `outputsEqual` / `splitDefaultsCalls` /
  `recordPlannedDefaults`, and the generator's `Helper.case` / `check_declared_journal` / `main`.
- Reach: the counts reach the dataset PUT only through `planForkVision`; the generation update through `applyInTx`;
  the recorder and declaration changes reach only the golden tests.
- Codex regenerated all 839 cases in memory and ran the Python counterexamples of F2 and F4. Go tests were not
  re-run (the lead's gate at d4da7a894 stands). Count-to-commit concurrency excluded per the brief.

## Findings

### F1. Route skips the fork's model-change refusal for non-string model ids (commit 2)
- UNIT: commit 2. VERDICT: defect. Severity: Low (Codex: Medium; downgraded, the input is a non-string or
  object-valued `vision_retrieval_id` supplied through `parser_config.ext`). VERIFIED by code trace.
- REASON: Go gates the decision on `VisionKeysChanged` (per-key Python `==`) before the schema inputs, and
  `pyvalue.Str` prints a `map[string]any` in Go syntax; prod has no per-key gate, it compares
  `str(cfg.get("vision_retrieval_id"))` inside `_vision_change_decision`.
- Scenario: vision-off dataset with points; ext changes `vision_retrieval_id` from `true` to `1`. Python `True == 1`,
  so `VisionKeysChanged` returns nothing and `decideForkVision` returns nil (no counts, save proceeds); prod computes
  `'True'` vs `'1'`, refuses. Second shape: string `"map[a:x]"` vs object `{"a":"x"}` stringify equal in Go
  (`fmt.Sprint` fallback) and differ in prod.
- EVIDENCE: internal/service/dataset/fork_vision_settings.go:172-176 (gate), internal/forksettings/dataset.go:195-204
  (`pyEqual` per key), internal/forksettings/vision.go:145-147 (`pyvalue.Str`), internal/pyvalue/repr.go:124-159
  (`Repr` default `fmt.Sprint(v)` for `map[string]any`), vendor dataset_api_service.py:375-381 and :1065 (prod calls
  `_vision_save_decision` on every dict `parser_config`), vendor validation_utils.py:641 (`ext: dict`),
  internal/forksettings/parser_config.go:284-296 (ext flattened into the config).
- SCOPE: the route's early exit (drop or align the per-key gate with the schema-input comparison), the model
  conversion for non-string values (same root as RC-541's map repr), one parity case per shape. Alternatively
  register it with RC-541 (same `pyvalue.Repr` map root) if the lead rules it Low/C.

### F2. The "no-op write" declaration check discards existing write positions (commit 3)
- UNIT: commit 3. VERDICT: risk. Severity: Low (Codex: Medium; downgraded, both current declarations are correct
  and the Go comparator compares effects in strict order against the declared journal, so no case is hidden today).
  VERIFIED (code read; Codex ran the counterexample).
- REASON: `check_declared_journal` compares the non-write effect sequences after removing every
  `DocumentService.update_parser_config` record, plus `count(write) >`, so a declaration that moves the fork's own
  write relative to `reparse_blocked` / the reset, or adds several writes, passes the stop. The brief's "difference
  beyond its kind" stop is therefore weaker than documented for this kind.
- Scenario: a future RC-540-style declaration listing both writes before `reparse_blocked` and the reset generates
  without a stop; Go then pins the wrong order as the lab journal.
- EVIDENCE: vision_sidecar/harness/gen_fork_settings_golden.py:155-172 (esp. :165-168).
- SCOPE: `check_declared_journal` only: require the fork's effect list to be a subsequence of the journal's with
  exactly the declared number of extra write records (or require the extra writes to be named in the declaration).
  `pure call` is fine as is (defaults are a multiset in Go too).

### F3. Go recorder omits get_parser_config on two unexercised helper paths (commit 3)
- UNIT: commit 3. VERDICT: nit. Severity: Low. VERIFIED that no golden case reaches them.
- REASON: `recordPlannedDefaults` records only successful plan steps with a non-empty `DefaultsFor`; a direct
  `update_chunk_method` helper call with `chunk_method: ""` (computes defaults, records nothing) or an unknown method
  (errors before recording) would differ from the fork's recorder, which logs before calling.
- Impact today: none. The 12 `update_chunk_method` golden cases include neither shape (checked in the JSON); an
  empty-method case would fail visibly, an unknown method is compared by exception class only. The PATCH path never
  reaches them (truthiness check at document.go:569).
- EVIDENCE: internal/forksettings/golden_test.go:485-493, internal/forksettings/document.go:569,
  gen_fork_settings_golden.py:1005-1015.
- SCOPE: the recorder comment ("on every path" is not claimed by code but is by the brief's Q4) or the recorder;
  no production code.

### F4. RC-538's "no defect on the route" misses a reachable PATCH divergence (register)
- UNIT: register (RC-538). VERDICT: defect (register accuracy; the divergence itself is pre-existing). Severity: Low.
  Prod side VERIFIED by reading the vendored route; Go side from Codex's trace (not re-run here).
- REASON: when a method-switch PATCH's merge comes out empty (e.g. stored `{"artifact_enrichment_enabled": true}`,
  body `{"chunk_method":"book","parser_config_reset_keys":["artifact_enrichment_enabled"]}`), prod's
  `update_chunk_method` sees `not req.get("parser_config")`, rebuilds the config from the ORIGINAL
  `doc.parser_config` and replaces the route's `remove_keys` with `["ext"]|None`, so the reset key survives; Go's
  separate merged-config write deletes it before the defaults write. No golden case combines a method switch with
  reset keys, and neither RC-538 helper case has an exact PATCH twin.
- EVIDENCE: vendor document_api_service.py:119-125 (defaults_only rebuild, remove_keys replaced), vendor
  document_api.py:364-381 (carried / update_chunk_method call), internal/forksettings/document.go:529-555 (Go plans
  the merged write with RemoveKeys), register 1546d7c06 RC-538 "Measured" and "Lab: D" bullets.
- SCOPE: RC-538's reach text; a new register entry for the prod behaviour (reset keys dropped when the merge is
  empty on a method switch; prod defect candidate, Go behaviour is the intended one); one PATCH parity case for the
  combined input (it would need a declaration or rule).

### F5. RC-540 cost and RC-541 citation are wrong (register)
- UNIT: register (RC-540, RC-541). VERDICT: nit. Severity: Low. VERIFIED.
- REASON: RC-540 says "one extra row write per such PATCH"; the DAO takes the row FOR UPDATE, then returns before any
  UPDATE when apply reports no write or the JSON is unchanged, so the cost is an extra locked read/transaction (and a
  read failure can fail the PATCH), not a write. RC-541 cites `forksettings/normalise.go:74` for the ext flattening;
  that line reads template-group ids. The flattening is `internal/forksettings/parser_config.go:284`
  (`flattenParserConfigExt`).
- EVIDENCE: internal/dao/fork_profile.go:359-398 (`!write` return at :386, equal-JSON return at :394),
  internal/forksettings/reset_config_test.go:101-125 (writes `[false]` / `[false, true]`),
  internal/forksettings/normalise.go:67-78.
- SCOPE: register text only; classes C/Low stay.

## Verified clean
- Q1: `VisionChangeDecision` follows `_vision_change_decision` order (none/inert; model refuse on current+legacy;
  sparse refuse from non-off mode; bump on empty current; stage raise; in place) and its texts, except the declared
  RC-333 stage rule and the RC-541 repr gap (internal/forksettings/vision.go:208-232 vs vendor
  dataset_api_service.py:423-452). The route maps refuse/bump/in-place correctly; the current collection is counted
  unfiltered, the legacy by `kb_id` (fork_vision_settings.go:335-361, :367-403).
- Q2: the generator executes vendored statements for update_dataset, merge_parser_config, update_document and
  update_chunk_method; the reset stub applies and records the carried write only under `parser_config or
  remove_keys`, and a refused reset writes nothing.
- Q3: missing case, already rule-marked, no calls, journal equal to the fork's all stop generation
  (gen_fork_settings_golden.py:1214-1226, :2275-2280, :157-158); `lab_output = dict(fork["output"], calls=...)`
  keeps prod's `return` and `stored_after` by construction. Gap: F2.
- Q4: `outputsEqual` relaxes only `get_parser_config` (multiset); key sets, other keys and effect order are strict
  (golden_test.go:276-301, pinned by TestGoldenCallsComparator :303-331). Gap: F3 (unexercised).
- Q5: RC-539 (D) and the RC-333 note match the code; RC-540/541 classes fit after F5's text fixes.

## Tests touched
Not re-run by this review (read-only). Relevant pins: internal/forksettings/golden_test.go (TestGoldenCases,
TestGoldenCallsComparator), internal/forksettings/reset_config_test.go (TestEmptyParserConfigPlansANoOpWrite),
internal/forksettings/vision_test.go, internal/service/dataset/fork_vision_settings_test.go.

## Verdict
Codex: REVISE. Agent after verification: SHIP WITH FIXES. No finding changes a realistic save outcome: F1 needs a
non-string model id through ext, F2/F3 are harness-guard gaps with no hidden case today, F4/F5 are register
corrections (F4 adds one entry for a pre-existing prod behaviour). Fix F2 and the register texts (F4, F5) before
U8; rule F1 (fix the gate, or register it with RC-541's root).
