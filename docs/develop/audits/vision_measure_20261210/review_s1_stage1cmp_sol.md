# Review: S1 stage1cmp.py + run_stage1.sh (commit 2eabf9d01c)

Reviewer: codex gpt-6.2-sol (profile: default), Codex 0.175.0 app binary, `-s read-only`, exit 0. Raw output:
/tmp/ragflow-go-codex-review-s1.out (lines 5390-5432). Codex verdict: REVISE (one BLOCKER). Every finding was
re-checked by the codex-code-reviewer agent against the code; severities below are the agent's after
verification. `git status` after the run: unchanged apart from this file. `.serena/project.yml` md5 unchanged.

## Findings

### F1. G4 comparator is looser than R2-6
- UNIT: S1 / G4 (`g4_compare`)
- VERDICT: FIX (required before the run). Codex: BLOCKER; downgraded because the looseness only admits
  near-tie differences in the last score block, not a broad false pass.
- REASON: blocks use a 1e-6 tolerance chained from the block start, and any member change anywhere in the block
  that holds rank 20 passes. R2-6 allows order changes inside exact-score blocks and one different member at
  rank 20 whose score equals M2's rank-20 score.
- EVIDENCE: stage1cmp.py:129-151. runs.jsonl lead-tcm-06 (b) ranks 19/20 = 11.881043 / 11.881042 (difference
  1e-6, no real tie) form one block, so a different rank-19 member passes. For cap-01 (real tie 6.8772216 at
  19/20), replacing both members passes. Agent re-read: lead-tcm-06 is the only (b) list with adjacent scores
  0 < d <= 1e-6.
- SCOPE: `g4_compare` and its selftest cases. Use exact equality on the stored float values (both come from the
  same server, read back through the same JSON path; G1 can keep its tolerance for the score check), and allow a
  membership change only at position 20.

### F2. `HARNESS_TIMEOUT` does not bound the container
- UNIT: S1 / run_stage1.sh
- VERDICT: FIX (required before the long scans). Pre-existing: run_harness.sh:17 has the same pattern.
- REASON: `timeout` sends TERM to the `docker run` client. With the default sig-proxy the client forwards it to
  the container and keeps waiting. PID 1 there is python with default TERM handling, and the kernel ignores that
  signal for a namespace init. The worker keeps running, so neither exit 124 nor the exit record arrives at the
  timeout.
- Second part (Low): `"timeout_s": %s` writes `HARNESS_TIMEOUT` unquoted. `timeout` accepts `3h` or `.5`, which
  then gives an invalid JSON line in s1cmp_exit.jsonl.
- EVIDENCE: run_stage1.sh:15-23, 27-28. Inferred from Docker and kernel semantics; not reproduced (that needs a
  throwaway container).
- SCOPE: run_stage1.sh only. Add `--init` so tini is PID 1 and python dies on TERM, plus `timeout -k <grace>` or a
  trap that runs `docker kill vision-stage1-$$`. Write the timeout as a JSON string or check that it is an integer.

### F3. A failed gate before D1 can abort `gates` without persisting any result
- UNIT: S1 / gates failure reporting
- VERDICT: FIX
- REASON: the D1 loop has no try/except. Any exception there (G5 unavailable and the direct
  `_toolkit_gaussian_pool` import, the G5 RuntimeError in `Pooling.g32`, or a retrieve HTTP error) escapes
  `gates()` before `merge_preflight`. The G1/G4/G5 results then exist only on stdout.
- EVIDENCE: stage1cmp.py:306, 365-397 (no guard), 240-249 (raises), 415 (only write). Codex reproduced the
  unavailable-toolkit case offline: no "gates" record written.
- SCOPE: `gates()`: persist after each gate block, or wrap D1 so it records the failure as a gate.

### F4. Recheck-dropped scan points skip G2/G5 but count toward `scan_complete`
- UNIT: S1 / scan accounting
- VERDICT: FIX (Low)
- REASON: design G2 says "for every streamed point". Points the recheck drops are counted in `streamed` (so
  `streamed == filtered` holds) but are never pooled or checked, and no gate requires `dropped_recheck == 0`.
- EVIDENCE: stage1cmp.py:478-482, 520, 541. Codex fixture: `available_int="0"` (a string, which Qdrant's range
  filter does not match) passed with kept=129 of streamed=130 and G2/G5 green. M2 recorded 0 drops in (b), so
  live impact is unlikely.
- SCOPE: `_scan`: run G2/G5 before the recheck, or gate/report `dropped_recheck` explicitly.

### F5. The G5 WARNING capture cannot see the toolkit's own logger
- UNIT: S1 / G5 capture
- VERDICT: FIX (Low)
- REASON: `visual_rag` sets `propagate = False` on its package logger. Capture sits on the root logger only, so a
  WARNING from `visual_rag.*` during `_toolkit_gaussian_pool` is never recorded. The vendored fallback warning
  (`rag.llm...`) and `is_toolkit_available` (`rag.utils.vision_rag`) do propagate and are captured.
  `pooling.py` itself logs only at debug today, so this is a coverage gap, not a present miss.
- EVIDENCE: .runtime/vision/site-packages/visual_rag/__init__.py:68-74; stage1cmp.py:252-259.
- SCOPE: `setup()`: also attach Capture to `logging.getLogger("visual_rag")`.

### F6. G1 trusts the input set and compares ids and scores only
- UNIT: S1 / G1, G4 and D1 inputs
- VERDICT: NIT
- REASON: (a) the gates iterate `runs.jsonl` and never check that it covers `H.questions()`. An empty or partial
  file would pass. (b) D1 bins by M2's stored scope, not by the `vision_scope_kwd` it just retrieved, and G1 does
  not compare scope.
- EVIDENCE: stage1cmp.py:287-288, 319, 361, 368-394. Today 83 questions = 83 M2 rows (agent check), so there is
  no live effect.
- SCOPE: assert the qid sets are equal; bin by the retrieved scope, or assert it equals M2's.

### F7. G4 does not check that the HasId mapping covers all 128 s1_ids
- UNIT: S1 / G4 input
- VERDICT: NIT (agent finding)
- REASON: a `_to_qdrant_point_id` mismatch for an s1 id outside the top 20 would shrink the stage-2 set silently.
  D1 asserts the mapping only for (c) points.
- EVIDENCE: stage1cmp.py:338-342.
- SCOPE: a `client.count(HasId + filter, exact=True) == len(s1_ids)` check per question (read-only POST /count).

### F8. Band fetch gives up when the recheck leaves fewer than 128 from a full page
- UNIT: S1 / G3 `server_band_fetch`
- VERDICT: NIT. It fails closed: `complete=False` fails G3.
- EVIDENCE: stage1cmp.py:160-163.
- SCOPE: double while `raw == limit` even when short.

### F9. Sizing and reporting details
- UNIT: S1 / scan output
- VERDICT: NIT
- Points:
  - The `max(50, …)` floor can recommend a batch above the linear 2 GB model (Codex: base 1.45 GB, peak 4 GB →
    model ≈25, output 50).
  - The pilot overshoots `--limit` by up to one batch. The projection uses the actual count, so it is correct.
  - `d1_summary` omits bins with zero occupancy, where the design says "bin counts are reported".
- EVIDENCE: stage1cmp.py:513, 568-570, 420-433.
- SCOPE: as named.

## Verified clean
- G1: (c) re-run through `H.variant(...,"c")` (limit 21, id tie rule, tie flag), ids in order, scores ≤1e-6, tie
  flag compared. `points_count` gate before (gates) and before/after each scan equals 270473/4103/3165.
- G3 set rule (`g3_compare`) and band doubling match r2. The symmetric difference is allowed only for ids within
  1e-4 of the server's rank-128 score, and a client id missing from the server list fails.
- D1: gap = maxsim(q, late) − maxsim(q, dense) in float64 per (question, (c) point). The bins t≤1 / (1,4] /
  (4,12] / >12 are disjoint (selftest edges). There is a min-5 readability flag per dataset × scope × bin, and the
  t≤1 zero-gap gate is set at 1e-5. Retrieval by mapped id runs in chunks of 10 and asserts count, payload-id set
  and both vectors present.
- G5: `Pooling` calls `_toolkit_gaussian_pool` directly. `is_toolkit_available` is called once after Capture is
  attached (before `load_vendored`).
- Scorer equivalence: `maxsim_batch` equals `maxsim`, and the -inf mask stops padding from winning (selftest
  negative case). Empty dense rows are excluded before padding. The score matrix at batch 100 is about 30 MB.
- Read-only: every call is GET, or POST `/points` (retrieve), `/points/query`, `/points/scroll` or
  `/points/count`, all allowlisted by `READ_POST`. There is no `H.encoder`, no `/retrieval` and no API token, and
  the launcher joins no model-egress network.

## Tests touched
None in this commit. Host selftest: 25 checks (Codex re-ran it, all pass). Not covered by the selftest: F1's
near-tie and multi-member cases, F4, F5, and launcher timeout behaviour.

## Impact checked
- CodeGraph CLI `callers` (agent) and `explore`/`callers` (Codex) on harness `recheck`, `vision_filter`,
  `point_record`, `_query`, `variant`, `collection_names`, `take_logs`, `load_vendored`, `qdrant_client`/
  `readonly_transport`, `kb_rows`, `questions`, `load_emb`. Readers: stage1cmp.py (new) and harness.py's own
  `preflight`/`run`/`encode`. harness.py is unchanged, so stage1cmp is a leaf and no existing reader is affected.
- Vendored semantics read directly (Serena is blind to the sidecar): vision_retrieval_model.py:743-878,
  vision_rag.py:661-692, qdrant_conn.py:204-216; installed qdrant_client points_api retrieve route (Codex).
- Data: res/runs.jsonl (83 rows; s1_ids all 128; (b) dropped 0; ties as in the brief).

## Verdict
ACCEPT WITH FIXES. F1 and F2 before the run. F3-F5 are cheap and recommended. F6-F9 are optional. F2 is
pre-existing (run_harness.sh); the other findings are new in this commit.
