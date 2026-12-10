# Review: S2 stage1cmp.py (30a48c5ed2), TIER regular

Reviewer: codex gpt-6.2-sol (profile: default; Codex app 0.175.0), findings verified and re-graded by the Claude reviewer agent.
Scope: `git show 30a48c5ed2 -- docs/develop/audits/vision_measure_20261210/stage1cmp.py`.

## Impact checked

CodeGraph does not usefully index this audit script, so the files were read directly: stage1cmp.py, harness.py and run_stage1.sh.
- `_scan` (scan/scan2) -> `s2_checkpoint` -> `top_ranked`, `rank_of`, `band_ids`, `page_key`. Reader: `_server`.
- `_server` -> `stage2`, `d_query`, `p_stage1`, `_hits`, `p_set`, `survival`, `fidelity`, `region_share`, `g4_compare`, `counts`.
- harness: `vision_filter` (must and must_not lists exist, so `.append` is safe), `recheck`, `point_record` (scope default "page"; page via `page_num`, the same as the scan's index), `_query` "b" (prefetch with the filter, outer query without one, limit 20, re-check, sort by -score), `_vision_pages` (dedup by candidate_key, then (doc_id, page)).
- Vendored: `pool_multivector_rows` (782-803) returns every token, normalised, when n <= max_rows. With r = ceil(n/24), n > r for every n >= 2, and n = 1 gives r = 1, so E24's row count equals `e24_rows(n)`. `_toolkit_gaussian_pool` (869-878).
- Readers of `S2_REQUIRED_GATES`: `_scan` (checkpoint written only when every gate passed) and `_server` (refuses a checkpoint that is not ok).
- `main`: scan2 and server are dispatched to `scan` and `server`. run_stage1.sh passes subcommands through.

## Answers to Q1-Q5

- Q1 OK: E24 and G32 are appended in the same loop iteration as pids, after the same `continue`s. Per-batch score blocks are concatenated in batch order, so the three matrices stay index-aligned with pids. Pages keep `dense`. Non-pages get `pool.rows(late, r)`. G32 is `pool.g32(dense)`.
- Q2 OK for E24 and G32: `np.partition` at index m-n gives the n-th largest score, ties are included, and then `ranked` applies (-score, id). `rank_of` matches it, because numpy unicode `<` orders by code point like Python str. E24/G32 survival (rank <= 128) uses exactly the set sent to stage 2 (heap[:128]). P survival is membership in the actual Qdrant-id set. D survival is not consistent with D's set (F1).
- Q3 OK for the shapes: `stage2` = filter + HasId, vision_late, limit 20, then the re-check (G4's shape). `d_query` = harness `_query` "b" with the prefetch limit k, on the single collection returned by `collection()`. `p_stage1` = filter + must_not region, vision_dense, limit 128. The D128 gate is vacuous on failure (F3).
- Q4: the checkpoint is written only when every required gate passes, and a stale checkpoint is unlinked before `_scan`. scan2 never calls `merge_preflight`. Per-call failures are excluded and counted. Server stale outputs and void handling: F2. D128 and failed calls: F3.
- Q5 OK: three 30 x 267,650 float64 matrices are about 64 MB each, about 300 MB at peak with the per-batch lists. The checkpoint holds heaps (3 x 30 x 2048), meta (<= about 184k entries) and a page index of 267k ids, which is tens of MB in JSON. Psychology's checkpoint is 5.7 MB. Nothing approaches 6 GB.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| F1 | Medium | stage1cmp.py:952-953, 982 | D-rung survival is computed from the client R32 rank (`rank_kept("R32", k)`), but D's cascade is fed by the server's prefetch top-k. G3 verifies client=server only at k=128, and even there only up to the 1e-4 band. At 256/512/1024/2048 and D@P, nothing checks the client rank against the server set. A (c) point within the band at rank k is credited as surviving, while the server set that produced the paired cascade may exclude it. | Measure D survival on the server set: one `vision_dense` query (filter, limit k, re-check) per rung gives the actual ids (cheap at these sizes), or the prefetch membership. Alternatively record per rung the (c) points whose score lies within 1e-4 of the rank-k score and report them as band. | VERIFIED |
| F2 | Medium | stage1cmp.py:917-923, 992, 1005; 761 | Server outputs from an earlier run are not cleared at start. A void run (count changed) writes a void server.json but leaves the old `s1cmp_<ds>.jsonl`. A run that raises after the `os.replace` at :992 (the final `counts` call, say) leaves the new jsonl beside the old `ok: true` server.json. Likewise a stale `s1cmp_<ds>_scan_failed.json` survives a later passing scan2. S3 can then pair rows with a summary from another run. | At server start, unlink `s1cmp_<ds>.jsonl` and `s1cmp_<ds>_server.json`, as scan2 does for the checkpoint. At scan2 start, unlink `_scan_failed.json` too. | VERIFIED (Codex in-memory replay plus code read) |
| F3 | Medium | stage1cmp.py:998-999, 944-950 | `d128_reproduces_m2_b` is tautological: every question either adds to `d128` or increments `failed_calls["D128"]`, so `len(d128) == n - failed` always holds. If every D128 call fails, the gate passes with n=0 (Codex replay: exit 0, `SERVER_MUSIC PASS`). More generally `failed_calls` never affects `ok`. A systematic failure, such as a HasId type error on every E24/G32/P call, still yields PASS. | Gate on `failed_calls.get("D128", 0) == 0` (D128 is the G4 anchor; design G4 says "for every question"), or at least on `len(d128) > 0`. Surface `failed_calls` in the marker outcome, or add a gate that fails when a candidate failed on every question. | VERIFIED |
| F4 | Low | stage1cmp.py:977-978 | D@P runs only if P fully succeeded. When P's stage 1 succeeded and its stage 2 failed, the set size was known, but D@P is neither run nor counted in `failed_calls`. A measurement silently disappears. | Keep P's set size from before stage 2 and run D@P on it, or record the skip as an excluded call. | VERIFIED |
| F5 | Low | stage1cmp.py (`_server` entry) | The server phase checks only the scan2 gates. It does not confirm that the S1 preflight gates (G1, G4, G5, D1's t<=1 bin, the design's precondition "before any candidate number counts") passed in `s1cmp_preflight.json`. | Read `s1cmp_preflight.json` and refuse to run unless the gates section is ok. | VERIFIED (absence) |
| F6 | Low / info | stage1cmp.py:783-785 | `band_ids` is computed from the top 2048 only. The band at rank 128 would be truncated only if more than 1,920 points tied within 1e-4. This is unrealistic, and the cutoff itself stays correct. | None needed; possibly note it. | VERIFIED, no action |

Killed: Codex rated F1 and F2 High and gave the verdict DO NOT SHIP. Both were downgraded to Medium. F1 affects only (c) points inside the 1e-4 band at each rung, and a secondary D measure at that. F2 needs a crash or a void run plus a careless S3 read, and the status markers record the error or void.

## Verified clean

E24/G32 computation and alignment; top_ranked/rank_of/band_ids tie order (selftest 40/40, mutants killed per the invoker); `p_set`, the page key consistency between the scan (`H.page_num`) and `point_record`; stage2/d_query/p_stage1 shapes; the scope counts (A1); checkpoint gating and the stale-checkpoint unlink; S1 preflight not overwritten by scan2; memory headroom.

## Tests touched

Only the selftest additions (e24_rows, top_ranked, rank_of, band_ids, p_set, survival, fidelity, region_share). The server orchestration (`_server`, gate composition) has no selftest; F3 would have been caught by one.

## Note

During this review the invoker's own Psychology scan2 and server runs landed: `res/s1cmp_Psychology_{scan.json,status.jsonl,server.json}.jsonl`. Both exited 0, d128 n=20, failed_calls {}. Codex ran read-only and wrote nothing (its replay patched writes in memory).

## Verdict

ACCEPT WITH FIXES (F1-F3 before the TCM/music S2 runs count; F4-F5 cheap). Psychology's run that has already landed is unaffected by F2 and F3 (no failures). F1 applies to its D rungs.
