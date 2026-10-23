# Review r1 — R1 implementation (commit 595e0aa85, TIER: complex)

Reviewer: codex gpt-6-astra (profile: default), findings verified in-model against the worktree.
Raw Codex output: /tmp/claude-1000/-home-jo-rf-ragflow-go/1d5bbeb2-2010-4870-882f-512d1b3cd9be/scratchpad/codex_r1.out

## Impact checked

CodeGraph index present in the worktree (`.codegraph/`). Serena resolved the Go references; its Python lookup
failed because `vision_sidecar/` is git-ignored for Serena, so Python reachability was read from source.

| Symbol | Tool | Writers / readers / callers found |
|---|---|---|
| `WorkerResult` (+ `RerankFallback`) | CodeGraph | written by `decodeResult` and test fixtures; read by `PoolWorker.Retrieve`, `Shell.retrieve` |
| `decodeResult` | CodeGraph, Serena | `PoolWorker.Retrieve`, `CheckResult`, decoder tests |
| `CheckResult` | CodeGraph, Serena | installed as `CheckAnswer` by `startForkRetrieval` (`internal/server/api/fork_retrieval.go:47`) ← `startServer` (`server.go:200`, api mode only); a rejected frame kills the worker |
| `Shell.retrieve` / `warnRerankFallback` | CodeGraph, source | warning at `route.go:645-647` before refusal/error handling; marker at `route.go:722-725` after scope/recheck |
| `Worker.handle` / nested `reply` / `Worker.encode` | CodeGraph, source | `handle` called only by query `main`; all five result exits use `reply`; `encode` direct callers are `reply` and `FrameTests` |
| query `main` frames outside `handle` | source | only `ready` and `fatal` (`canonical_query.py:775-792`), which are not result frames and correctly omit the key |
| `RerankFallbackRecorder` / `RERANK_*` | CodeGraph, grep (literals) | query `Worker.__init__` (`canonical_query.py:602-603`), answer `load_answer_modules` (`canonical_answer.py:269`), tests in `test_canonical_answer.py` (templates pinned against vendored `search.py` at :340-346) |
| fork warning sites | source | `vendor/rag/nlp/search.py:2153` (multimodal), `:2193` (cross_encoder), both `logging.warning` inside `_rerank_candidates_post_fusion` |

No wire drift found: QUERY.md, `Worker.encode`, Go `WorkerResult`/`RerankFallback` tags and the golden
`vision_sidecar/testdata/q1_rerank_fallback_result.json` (keys ok, ranks, request_id, rerank_fallback, type) agree.
The success marker matches `getResult`'s success body (`answers.go:31-43`: no `message` on success).

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium | `docs/develop/audits/vision_critical_path_20261018/handover_s2f_r1.md:27-29`, `w2b_design.md` §2 (rollout sentence); `internal/forkquery/worker/pool.go:221-231` | The rollout (restart api from R1, then merge the sidecar) protects decoder compatibility but never activates R1: the pool serves a live worker until it dies, and workers spawned before the merge keep the pre-R1 Python loaded. | Add a step after the merge: restart the api (or otherwise recycle the query workers), then run §5's live cell (stop `answer-rerank-egress`, one reranked TCM retrieval, expect WARNING + marker; restore; re-run). Otherwise the live cell fails or is skipped misleadingly. | VERIFIED |
| 2 | Low | `vision_sidecar/canonical_query.py:698-705` | When only a record is unencodable (lone surrogate in `str(exc)`, or a record that pushes the frame over `MAX_OUTPUT`), a successful answer is replaced by an `output_*` boundary: the request that would have answered 200 before R1 now fails, and Go logs nothing (`rerank_fallback: []`). | On `BoundaryError`, retry `encode_frame(dict(answer, rerank_fallback=[]))` before the boundary replacement, so a diagnostic field cannot fail an otherwise encodable answer (the records are still dropped, as decided). Trigger is rare; this is a check on brief decision 1. | VERIFIED (code path); trigger frequency SUSPECTED low |
| 3 | Low | `vision_sidecar/test_canonical_query.py:989-1006` | Worker-side end-to-end pins cover populated ok and refused frames, the encode replacement and empty lists, but no populated `error` frame or populated `boundary` frame (e.g. a rerank fallback followed by an exception or a `SideEffectDenied`); those cells are pinned only by Go with synthetic frames (`rerank_fallback_test.go` TestRerankFallbackOnOtherOutcomes). A mutant that drops records on the `error`/`boundary` exits would survive the Python suite. | Add one worker pin per missing cell (fallback then exception; fallback then denied side effect), or record the gap. | VERIFIED |

## Verified clean

- Spec §5 bullets: recorder moved unchanged (diff is a pure move plus `cq.` repointing; no alias left);
  installed once per process per mode; `reset()` before the request and `take()` on every result exit
  (validation boundary, request_invalid, vision boundary, vision error, ok/refused/denied/error).
- Go: strict decode keeps `DisallowUnknownFields` and rejects extra record keys, wrong types, non-list shapes;
  absent key accepted (rollout direction old worker + new Go is safe). Warning only on decoded results, before the
  refusal precedence check; marker only on success, top level, not in `data`, never stored.
- Rollout safety direction: only the api mode spawns query workers (`startForkRetrieval` ← `startServer`), so the
  ingestor's bind mount of `vision_sidecar/` is not a decoder of these frames. New worker + old Go is avoided by the
  stated order as long as the api binary is the R1 build before the merge.
- Recorder lifecycle: the fork warnings fire inside the awaited coroutine on the request's event loop; one request
  per worker at a time; `take()` clears, `reset()` only guards between-request records (P4b equivalence accepted).
- Codex left the source tree unchanged (`git status`: only untracked `.codegraph/`, `.serena/` tool dirs and this file).

## Tests touched

Not re-run by this review beyond Codex's focused frame/recorder run (7 passed); its full host run hit sandbox
temp-dir errors (14), unrelated to the diff. The brief's Go, lab-runtime and mutation results were not re-run.
Open: §5's live cell (pending deploy).

## Verdict

ACCEPT WITH CHANGES — fix #1 (rollout doc) before deploying; #2 and #3 are small, optional hardening/test cells.
