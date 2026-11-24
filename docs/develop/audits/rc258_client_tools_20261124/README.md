# RC-258 lab unit: Go refuses a fork chat body carrying `tools` or `toolcall_session`, 2026-11-24

Register RC-258 (R7). Operator decision 2026-11-23: **refuse** (not strip) a chat request whose body carries `tools` or
`toolcall_session`. Lab unit independent of prod (refusing earlier is safe before or after the fork's route change).
Branch `lab/rc258-client-tools` (worktree `/home/jo/rf/ragflow_go-rc258`), commit `eb9c9ed6d`; merge `a91d58cd0`.

## Reach (code read, confirmed by the review's impact check)

- The only lab path that forwards a client body to the answer worker: handler POST `/chat/completions`
  (`internal/handler/chat_session.go:170`, raw body) → `ChatSessionService.ChatCompletions` (`chat_session.go:1274`)
  → `forkTurn` (`chat_fork.go:163` `forkRefusals`) → frame `Request: in.body` (`chat_fork.go:239`, the only builder)
  → sidecar `**req` into `dialog_service.async_chat` / `rag_agent` → `if toolcall_session and tools: bind_tools`
  (vendored `dialog_service.py:1319-1321`).
- The channel entry passes no body (`forkRoute` → `ErrForkChat`); the OpenAI-compatible route refuses fork datasets in
  `forkGuard` (`chat_pipeline.go:285-297`) before any worker.
- No lab client sends either key (`web/src`, `/home/jo/rf/rf-chat`: no hits).

## Change

- `forkanswer.RefuseClientTools = "client_tools"` with its reason; `forkRefusals` refuses when either key is present in
  the top-level body, whatever its value (null and `[]` included), right after the `llm_id` refusal and before any
  write. Presence, not truthiness: the decision's "carries", stricter than the fork's bind condition.
- Pins (`TestForkRefusals`, stream and non-stream each; the harness asserts no write, the lab text, code 102 and one SSE
  frame): tools + session, tools only, session only, `tools: []`, `toolcall_session: null`, `tools: null`, a new
  session (no `session_id`), and a differently-cased `Tools` served. `laberror_test.go` lists the new code.
- `go_lab_rebase_prompt.md`: the Go refusal list carries `client_tools` (sol F1).
- Not changed: the sidecar's own `run_turn` boundary refusals (the recorded decision puts the refusal in Go; the fork's
  route change is vendored when prod reports it).

## Evidence

| Check | Result | File |
|---|---|---|
| `go-lab-test.sh ./internal/service/... ./internal/forkanswer/... -v` (final tree) | EXIT 0; 13 packages ok, 0 `--- FAIL`; 16 `client_tools` subtests pass | `go_test.txt` |
| Mutant M1: the check disabled | 10 refusal subtests fail | `mutant_m1_removed.txt` |
| Mutant M2: `pyTruthy` instead of presence | the `[]` and null cells fail (4 subtests) | `mutant_m2_truthy.txt` |

M1 and M2 ran before the two cells added for F3 (`tools: null`, new session).

## Review

sol r1 (`review_sol_r1.md`, Codex gpt-6.2-sol): SHIP WITH CHANGES, no code defect. F1 (rebase prompt list) applied;
F2 (register lab line) applied with this record; F3 (a new-session cell, a `tools: null` cell) applied. Q1 (every entry
passes `forkRefusals` before any write), Q2 (order and cells) and Q3 (only the rebase prompt lists the codes; the web
shows the server's 102 text) answered with impact checked by the `codegraph` CLI.

## Deploy

2026-11-24 09:06Z.

- Preflight at 09:06:15Z (`deploy/preflight.txt`): 0 active `ingestion_task` rows; `task` rows below 1 are the 31
  failed `artifact_enrichment` rows and the 3 idle `visual_graph_due` markers.
- Binary: sha256 `a5bff5a5394172ee`, built with `build.sh --go` in the offline builder (root `build-u2adm`, output
  `bin-rc258`) from the worktree at `eb9c9ed6d` (Go code equal to the merge), linker Ubuntu LLD 20.1.8. `--api`,
  `--ingestor` and `--admin --help` print usage inside `ragflow-go-lab-app:local` (`deploy/help--*.txt`). Build log
  `deploy/build.txt`.
- Merge `a91d58cd0` into the main checkout, then at once:
  - the previous binary backed up as `ragflow-go-lab/backups/ragflow_server.pre-rc258-20261124T090624` (`fd2165c3`);
  - the new binary written and renamed into `build/bin`;
  - api, ingestor and admin recreated with `--no-deps --pull never --force-recreate` (started by 09:06:36Z).
- In each container: binary `a5bff5a5`, `/sidecar/manifest.json` `b0867dacaea346b0` (RC-244's), 0 restarts.
- Live refusal probe (`deploy/refusal_probe.py`, chat `966f337e`, nothing reaches a model): a stream body with `tools`
  and a non-stream body with `toolcall_session: null` both answer code 102 `lab refused client_tools: …`
  (`deploy/refusal_probe.json`); the chat's conversation count 57 before and after (`deploy/conversations.txt`; the
  bodies have no `session_id`, so a served turn would have created one).
- Stub turns (`rc250_dialog_snapshot_20261123/e2e_rc250.py`, `e2e_after/`): stream and non-stream http 200, 5 stub
  requests each; api `fork answer turn` outcome `final`, no refusals.
- Retrieval smoke 3/3 (Psychology, music, TCM): http 200, code 0, 30 chunks each (`deploy/retrieval_smoke.txt`).
- Logs since the recreate (`deploy/logs_*.txt`): api 77, ingestor 53, admin 40 lines; 0 `byte drift|traceback|panic`,
  0 error lines. The api log has no line naming `client_tools` for the probe's refusals.
- Rollback: restore the backup into `build/bin` (write and rename), revert the merge, recreate the three services.

## Gaps

- G1: the fork's own route refusal (prod's next unit) is not vendored yet; until then the lab refuses in Go only.
