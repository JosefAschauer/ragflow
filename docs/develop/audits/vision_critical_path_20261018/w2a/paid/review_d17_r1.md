# Review D17 r1 — W2a paid budget and turn cap (commit 1d7a93ced)

Reviewer: codex gpt-6.1-sol (profile: default), findings verified and extended in-model (Codex verdict alone: SHIP, no findings).
Scope: `git diff HEAD~1` on lab/w2a-budget (5 files). Read-only; no paid run.

## Impact checked

- **CodeGraph is NOT initialized in /home/jo/rf/ragflow_go-w2a-budget** (`codegraph callers TURN_SECONDS` -> "CodeGraph not initialized"; no `.codegraph/`). The brief said it works; run `codegraph init /home/jo/rf/ragflow_go-w2a-budget`. Serena could not resolve these Python module constants either. Impact was therefore traced by literal grep over the repo (the symbols are module-level literals; no importer outside `w2a_step0.py` / `test_w2a_step0.py`) plus reading every reader. This is a gap, not a CodeGraph-equivalent check.
- `TURN_SECONDS` (w2a_step0.py:71): `TurnCaps.__init__` default (:445, deadline checked on every chat call and every httpx attempt via `check_time`), worker `asyncio.wait_for(..., TURN_SECONDS)` (:921-922), driver backstop `TURN_SECONDS + BACKSTOP_MARGIN` = 960 s (:1328; reset on `turn_start` and turn end, :1348/:1350). In-worker deadline (900) still fires 60 s before the backstop kill (960). Stub mode shares the same cap; step-0 turns were 64-124 s, unaffected. The startup/`rerank_before` phase now gets 960 s before the backstop (was 660); harmless.
- `TOKEN_BUDGET` (:130): `turn_loop` default (:829, `spent >= token_budget` :847), argparse `--token-budget` default (:1524), positivity check (:1259), passed into the worker config (:1302) and `turn_loop` (:941). Paid-only; stub unaffected.
- `STEP1_TOKEN_PROJECTION` (:129): `step1_gate` only (:1195-1198, turn tokens x 13). Run 2's 651,739 tokens x 13 = 8.47 M now passes this condition.
- Neighbouring timeouts reached by a paid turn: OpenAI SDK default per-request timeout 600 s and 2 SDK retries (`.runtime/vision/site-packages/openai/_constants.py:9-10`), used by `OpenAI_APICV` which constructs its clients without timeout/max_retries (vendor `rag/llm/cv_model.py:756-765`); fork chat `Base` uses `LLM_TIMEOUT_SECONDS` (600) with SDK retries 0 (`chat_model.py:317-321`). Neither compose file nor the worker env sets `LLM_TIMEOUT_SECONDS` (worker env is `{"PATH": ...}`, w2a_step0.py:1308).

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium | w2a_step0.py:67-71; paid_design.md:123-125, :271-277; decisions.md:73 | The new 900 s turn cap is longer than the grounding call's own 600 s per-request bound (OpenAI SDK default, `OpenAI_APICV` sets none; SDK keeps 2 retries). Run 2's failure mode is not rescued: the stalled call started ~136 s into the turn, so under D17 the SDK times out at ~736 s and silently re-sends the same ~27k-token request (a second HTTP attempt; the abandoned one returns no usage, so the budget does not count it). Outcomes: the retry answers before 900 s -> turn ok but `step1_gate` FAILs on attempts != ids (:1182); or it hangs -> `turn_deadline` at 900 s; or both SDK retries fail -> `**ERROR**` -> provider error stop. The cap only helps replies that take longer than the remaining turn time but under 600 s per request. In steps 2-3 a recovered SDK retry is only a finding (:1132), not a `paid_stop` reason (:801-822), so the run continues — a path that was unreachable under the 600 s turn cap (every call started after the turn did, so the turn deadline always fired first). | State this in the D17 section of paid_design.md (and D17 if the operator wants): the effective per-request bound stays 600 s with up to 2 SDK retries; decide whether `paid_stop` should stop on attempts > ids in steps 2-3 (as §2.9b already demands for `**ERROR**`-driven retries), or set the dialog's `vision_grounding_request_timeout_seconds` (operator setting). No constant change needed. | VERIFIED (code + SDK constants); SDK retry-on-timeout behaviour is the openai library's documented default |
| 2 | Medium (operational, pre-existing mount design) | docker/compose.w2a-paid.yml:69 | The service bind-mounts `/home/jo/rf/ragflow_go/vision_sidecar` (the main checkout), which still has `TURN_SECONDS = 600` and `STEP1_TOKEN_PROJECTION = TOKEN_BUDGET = 7_000_000` (main w2a_step0.py:70, :127-128). Running step 1 from this worktree before merging executes the old values; a healthy ~0.68 M turn then FAILs the 7 M projection gate and a stall stops at 600 s. The 95 host tests ran against the worktree copy, not the mounted one. | Merge to the main checkout before the run (vision_sidecar is live-mounted into the lab app containers: confirm no ingestion task RUNNING first) and check `grep ^TURN_SECONDS` in the mounted file. | VERIFIED |
| 3 | Low | docker/compose.w2a-paid.yml:14-15 | "the token budget is D15's 10 M (D17)" attributes the 10 M to D15, which approved 7 M. | "the token budget is D17's 10 M minus step 1's total". | VERIFIED |
| 4 | Low | paid_design.md:229-230 | The r2->v3 change table still reads "step-1 projection gate 7 M" / "default 7 M" without the "(10 M since D17)" annotation the other updated lines carry (:123, :133, :156). It is a dated changelog, so optional. | Append "(10 M since D17)" or leave as history. | VERIFIED |

Not findings: remaining 600 s / 7 M text in decisions.md D15, handovers, earlier reviews, w2a_design.md:93/:254, step0_findings.md and step1_findings.md is dated history and correct as such. The new comment at w2a_step0.py:67-68 and the TurnCaps docstring (:443) are accurate.

## Verified clean

- Driver backstop vs in-worker deadline: 960 > 900, 60 s margin preserved; ordering unchanged.
- Stub mode: unaffected apart from the longer shared cap; stop rule (boundary only) unchanged.
- `turn_loop` budget stop, argparse default and positivity check read `TOKEN_BUDGET` / the argument; no hard-coded 7 M left in code.
- `step1_gate` other conditions unchanged (G 25, total 27-28, ids = calls = attempts = responses).
- `git status`: tracked tree unchanged by the review; Codex's Serena start created untracked `.serena/` metadata in the worktree (not removed; delete or ignore).

## Tests touched

- test_w2a_step0.py:48-57 asserts `TURN_SECONDS == 900` and pins the boundary (900.0 allowed, 900.5 denied) through the `TurnCaps` default; :85-87 the recorder boundary at 900/901; :542, :573 now relative (`TURN_SECONDS + 1`) — fine because :49 pins the value; :1213-1214 pin `STEP1_TOKEN_PROJECTION` and `TOKEN_BUDGET` at 10 M. A revert of any constant to 600 / 7 M fails a test (Codex mutated each constant in memory: each pin failed; 34 targeted tests pass unmutated). No pin for the argparse default being `TOKEN_BUDGET` (pre-existing, it reads the constant) and none for the SDK-timeout-inside-turn path of finding 1.

## Verdict

ACCEPT WITH CHANGES — the code change is correct and pinned. Before the paid re-run: merge to the main checkout so the mounted harness carries the new values (#2), and record #1 for the operator (the 900 s cap does not rescue a call that hangs for 600 s or more; a recovered SDK retry does not stop steps 2-3). #3/#4 are wording.
