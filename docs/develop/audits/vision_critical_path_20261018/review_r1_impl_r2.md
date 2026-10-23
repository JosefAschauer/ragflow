# Review r2 — R1 fix round (595e0aa85 → e6032ebcd, TIER: regular, final round)

Reviewer: codex gpt-6.1-sol (profile: default), findings verified in-model against the worktree.
Raw Codex output: /tmp/claude-1000/-home-jo-rf-ragflow-go/1d5bbeb2-2010-4870-882f-512d1b3cd9be/scratchpad/codex_r1_r2.out
Scope: `git diff 595e0aa85 e6032ebcd` (Worker.encode retry, QUERY.md, FrameTests, RUN_TURN_PROBE import, w2b_design §12).

## Impact checked

CodeGraph index present in the worktree. Python reachability confirmed from source where CodeGraph's name match was
ambiguous (73 `encode` definitions repo-wide).

| Symbol | Tool | Callers / readers found |
|---|---|---|
| `Worker.encode` | CodeGraph impact (via `boundary_code`), source | only nested `reply` in `Worker.handle` (all result exits: validation boundary, request_invalid, vision boundary, vision error, ok/refused/denied/error) and `FrameTests.test_output_is_finite_json` |
| `encode_frame` | source | `Worker.encode`, query `main` (ready/fatal frames, unchanged), tests |
| `boundary_code` | CodeGraph impact | `Worker.handle`, `reply`, `Worker.encode`, query `main`; answer mode has its own `answer_boundary`/`_boundary_values` (not touched) |
| `canonical_query` importers | grep (literal) | `canonical_admit.py`, `canonical_answer.py`, `canonical_validate.py`, tests; the recorder handler is installed only in `Worker.__init__`, so importers in other modes are unaffected |
| `GatewayReads.existing` (for §12 #3) | CodeGraph callers | `document_get_by_ids` adapter → fork `_existing_doc_ids` ← `_prune_deleted_chunks` (search.py:2543), which runs before `_rerank_candidates_post_fusion` (:2715/:2722) |
| probe strings in `test_canonical_answer.py` | source (literal scan of every `r"""` probe) | `cq.` used by LOADER_PROBE (:517 imports), RUN_TURN_PROBE (:601 imports, fixed here), ANSWER_LAUNCHER (:991 imports); ISOLATION/NARROW/CONVERSATION_PROBE do not use `cq` |

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium | `w2b_design.md:79-81` (§2), `handover_s2f_r1.md:28-29` | The operator-facing rollout still reads "restart api from R1, then merge"; only §12 #1 adds the post-merge api restart. A session following the handover or §2 leaves the pool's pre-merge workers serving and the §5 live cell fails (no record, no marker). Residue of r1 #1. | Replace both sentences with §12 #1's order (or point them at §12 #1). | VERIFIED |
| 2 | Low | `w2b_design.md:375-377` (§12 #1) | No rollback order: once the sidecar merge is live, reverting the api binary to pre-R1 Go before reverting the sidecar makes every result frame (and `CheckResult` on spawn) fail strict decode, so query retrieval stops. | Add one line: roll back the sidecar first (or both before an api restart). | VERIFIED (old decoder has no `RerankFallback` field and keeps `DisallowUnknownFields`, r1 verified clean) |
| 3 | Low | `test_canonical_query.py:221-230` | The new retry is pinned for one cell only (answer ok + records with a lone surrogate). The `output_limit` cell (records push an encodable answer over `MAX_OUTPUT`) and the double-failure cell have no pin; a mutant retrying only on `output_encoding` would survive. | Add one assert: answer ok + a record whose `error` exceeds `MAX_OUTPUT` → ok frame with `[]`. | VERIFIED (behaviour correct, probed below; pin missing) |

Killed: Codex's "§12 'Order taken' claims the rollout was executed" — in a resolutions list "order taken" reads as
the order adopted; nothing in §12 claims a deploy or a live cell result.

## Verified clean

- Check 1, `Worker.encode` matrix (probed on the host, plus Codex's 24+30 combinations): answer ok × records
  ok/empty → frame with records; answer ok × records unencodable (surrogate) → ok frame with `[]`; answer ok ×
  records over `MAX_OUTPUT` → ok frame with `[]`; answer unencodable × records empty/ok/unencodable → boundary
  named by the answer's own failure (`output_encoding` / `output_limit`) with `[]`. The retry's code overwrites the
  first code, so a record-caused first failure never mislabels an answer-caused boundary. QUERY.md (:123-125)
  matches; its parenthetical is an example, the size case is covered by "do not encode". An answer that fails while
  its records were encodable loses the records (Go logs nothing): that is the documented contract ("a frame
  replaced by an `encode_frame` boundary carries `[]`"), not a defect.
- Check 2: every probe that uses `cq.` imports `canonical_query as cq` inside the probe; RUN_TURN_PROBE's
  import (:601) precedes its use at :645; `canonical_answer` already imports `cq`, so the import adds no side effect.
- Check 3: §12 #2 matches code and pin (mutant "no retry" fails the third FrameTests assert). §12 #3 is honest:
  the only post-rerank gateway read in `Dealer.retrieval` is `annotate_group_displays` (search.py:2743); the
  `documents-exists` 500 injection (the existing error-frame cell) fires in `_prune_deleted_chunks` before the
  rerank, so it cannot carry records; `deny:` raises inside the rerank, before any WARNING. Not checked:
  `retrieval_by_children` (canonical_query.py:649) gateway reads for a world with parent chunks. Every exit does go
  through the same `reply`.
- Check 4: §12 #1 order is sufficient for the forward path: new Go accepts the key absent (old workers) and
  present; a worker respawned between merge and second restart is new Python under new Go (compatible); the
  second restart recycles the rest. Only the api spawns query workers; `canonical_admit`/`canonical_validate`
  import `canonical_query` but never construct `Worker`, and the merge is gated on no RUNNING ingestion.
- Codex left the tree unchanged (`git status`: only untracked `.codegraph/`, `.serena/`); no `__pycache__` created.

## Tests touched

Re-run here: host `python3 -B -m unittest test_canonical_query.FrameTests` (3 OK) and a host probe of the four
encode cells above. Codex ran 8 focused frame tests. Lab-runtime suite (153 OK), Go tests and the mutant were
supplied by the invoker, not re-run.

## Remaining risk

- Rollout instructions in §2/handover (#1): regression introduced by R1's own docs, caught loudly by the §5 live
  cell; no data risk.
- Rollback order (#2): new with R1 (strict decoder coupling), operational only.
- Worker-side error/boundary-with-records pins (§12 #3) and the encode size cell (#3): test gaps, behaviour
  correct by code reading and probe; Go pins the outcomes with synthetic frames.
- Pre-existing: the 19 `test_q1e_window` failures in the sandbox (no docker CLI/network) are identical on main.

## Verdict

SHIP WITH FIXES — #1 is a two-sentence doc fix to make before deploying; #2 and #3 are optional one-liners.
No code defect in the fix round.
