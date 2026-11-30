# Deploy 2026-11-30: Go binary `518a61da` (RC-352)

**Process note (operator decision open):** code review r2 ended FIX-THEN-SHIP. Its fix (`bcef4f2b6`, the reviewer's
own scoped change and three pins, all mutants killed) was merged and deployed without a third review round, which the
two-round cap leaves to the operator. Options: accept as is, or ask for one narrow review of `664218522..bcef4f2b6`.
Rollback to `b2d3bc7c`: `backups/ragflow_server.pre-rc352-20261130T162015Z` (see the last line).

- Source: `spike/go-qdrant-rc1` merge `0b545337d` of `lab/rc352-openai-think` (`c5afc9346` fix, `664218522` code r1
  fixes, `bcef4f2b6` code r2 fix). Built from the worktree `/home/jo/rf/ragflow_go-rc352` at `bcef4f2b6`;
  `git diff bcef4f2b6 0b545337d -- internal cmd` is empty, so the binary matches the merged tree.
- Build: offline `bash build.sh --go` in `ragflow-go-lab-builder:local` with the `build-u2adm` mounts, output
  `build-u2adm/bin-rc352/ragflow_server`, sha256 `518a61da5338fe16e1bc10b660eb8539b4c08a4685f3375e52c4aa3113328849`,
  linker Ubuntu LLD 20.1.8. `--api`, `--ingestor`, `--admin` help: exit 1 with usage (through `--entrypoint`).
- Gates on `bcef4f2b6`: `docker/go-lab-test.sh ./internal/service/...` rc 0 and `./internal/handler/...
  ./internal/server/... ./internal/channels/...` rc 0 (every package `ok`). Stub suite `test_chat_stub` 35 OK and
  `test_canonical_enrich` (imports the stub) 102 OK / 39 skipped in the lab image. `vendor_tool.py verify`: verified.
  Lab pyright on `chat_stub.py`: 3 errors, all on lines older than this change (lines 372 and 386, from Oct 8 and Nov 11).
- Mutants, each run on `bcef4f2b6` or on a file unchanged since its run, all killed: marker forwarding dropped; `lastModelFull` tag appends removed; close
  guard removed; OpenAI routing ignores the think state; native marker frame tag text restored; content bypasses the
  parser; channel ignores the flags; reasoning does not enter think; EndToThink sent when the block is closed; finish
  without `endReasoning`; reasoning entry without the pending close, without the answer flush, with an unconditional
  open; stub `reasoning_channel` ignored. One equivalent mutant (`closed ||` in `endReasoning`) led to removing that
  redundant check.
- Reviews (sol, session scratchpad, summarised in the design r2 section and the register): design r1 APPROVE WITH
  CHANGES (F1 lastModelFull, F2 marker forwarding, F3 close guard, F5 native double tag folded); code r1 FIX-THEN-SHIP
  (chat channels leaked reasoning once marker frames lost the tag text; reasoning-channel parser state) fixed in
  `664218522`; code r2 FIX-THEN-SHIP (reasoning entry order, reasoning after an inline close) fixed in `bcef4f2b6` with
  the reviewer's three pins. Review cap reached; residuals RC-369, RC-371.
- Preflight: 0 active `ingestion_task` rows (COMPLETED 157, FAILED 14, STOPPED 4); `task` rows with progress < 1: 3 idle
  `visual_graph_due` markers.
- Swap at `swap_time.txt` (20261130T162015Z): stopped api, ingestor, admin; backed up `b2d3bc7c` to
  `ragflow-go-lab/backups/ragflow_server.pre-rc352-20261130T162015Z`; `.new` + `mv -f`; `compose.go-app.yml up -d
  --no-deps --pull never --force-recreate`. All 3 containers run `518a61da` (sha256 inside each), RestartCount 0, API
  ping at once.
- Chat stub recreated (`compose.chat-stub.yml`, single-file bind mount kept the old inode): md5 inside = repo.
- Acceptance (`smoke_rc352.py`, result `post_518a61da/result.txt`): 54 checks, FAILS 2.
  - Inline mode (the RC-350 reply) and `reasoning_channel` mode: native deltas carry no tag text and join to T + BODY,
    one start and one end marker frame; native and legacy finals == FORK; OpenAI stream content deltas carry no
    reasoning, `reasoning_content` joins to `Stub reasoning line.`, content joins to BODY, `final_content` unchanged;
    OpenAI non-stream == BODY; Ask (inline) fork form; retrieval on Psychology, music, TCM: 30 chunks each.
  - The 2 FAILs: channel-mode Ask final has no think block. Go Ask sends `Thinking: false` and streams content only
    (upstream `87417d083`); the fork keeps the reasoning. Pre-existing, Ask untouched: registered RC-370.
  - Baseline on the old binary `b2d3bc7c` (`baseline_b2d3bc7c/`, old stub without the option): FAILS 12, every one an
    RC-352 check.
- Logs since the swap (`logs_*.txt`, api 122 lines, ingestor 53, admin 39): no `byte drift`, traceback, panic or
  error lines.
- Clients of the native marker-frame change: the served bundle `dist-da41bb363` appends `<think>` / `</think>\n\n`
  per flag (compiled `mergeAnswerChunk` in `chunk/js/index-*.js`), so the web view gets each tag once. `rf-chat-go`
  is not deployed (W6 f3 pending); when it is built it must read the flags. Chat channels: `consumeChannelStream`
  reads them (unit pins).
- Not exercised at runtime: the tool and agentic paths (unchanged producers; unit pins), a chat channel (unit pins),
  the web view driven in a browser.
- Rollback: copy `backups/ragflow_server.pre-rc352-20261130T162015Z` over `build/bin/ragflow_server` (`.new` +
  `mv -f`), then recreate the 3 services.
