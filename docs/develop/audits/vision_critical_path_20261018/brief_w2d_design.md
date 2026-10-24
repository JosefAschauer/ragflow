# Brief: W2d design (Go seam) with the W4 stream loop and W3's stream-path save (S3)

Role: planner. Read-only on code. Your only write is
`docs/develop/audits/vision_critical_path_20261018/w2d_design.md` (write it incrementally, section by section, so
an interrupted run leaves a usable file). No code edits, no commits, no container changes.

## Hard facts (verified 2026-10-23 in the main session)

- Repository `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1`, HEAD `0fda1738e` (register doc commit on top of
  the S3 handover `a828f38e6`). W2c merged `1aaa63116`, **not deployed**; the lab runs the R1 binary
  (`/home/jo/rf/ragflow-go-lab/build/bin/ragflow_server`).
- Rules: `AGENTS.md`, `.claude/CLAUDE.md`. Code lookup: CodeGraph CLI first (`codegraph explore|node|callers|callees|
  impact`, the directory is indexed), Serena `find_referencing_symbols` for method values/callbacks, grep only on a
  miss or for literals/config/prose. Impact analysis is your first step; the design needs an "Impact checked" section.
- Governing documents: `w0_design_v3.md` (v3.3, three review rounds) §4 Go seam, §5 stream loop/persistence/reload,
  §6 refusals, §2.4 sizing; `plan_v2.md` W2d, W3, W4; `vision_sidecar/ANSWER.md` (`fork-answer.v1`, the worker
  contract, already implemented in `vision_sidecar/canonical_answer.py`, W2b); `w2c_audit.md` §5, §7;
  `review_w2c_impl_r1.md` N2; `w2b_design.md` §12. **Where plan_v2 and w0_design_v3 differ, w0_design_v3 governs.**
  Known instance: plan_v2 W2d says the fork branch "streams worker events into `AsyncChatResult`"; w0 v3 §5.1 says
  the fork-only loop lives in `ChatCompletions` and does not use `AsyncChatResult`, `structureAnswer` or the upstream
  envelope code. Follow v3; state it.
- Startup pattern: plan_v2 names a new `cmd/fork_answer.go` on `build.sh`'s list. In the tree, the query pool starts
  from `internal/server/api/fork_retrieval.go` / `fork_admission.go`, and `build.sh:798` builds only
  `cmd/ragflow_server.go cmd/deepdoc_server_ee.go`. Follow the existing `internal/server/api` startup pattern unless
  you find a concrete reason not to; do not invent a `cmd/` file.
- Worker pool: `internal/forkquery/worker/` (`pool.go` `Pool.Call:254`, `process.go` `call:216`, `exchange:282`).
  `call`/`exchange` are strictly one request → one result frame. `Start.Protocol()` returns `QueryProtocol`,
  `Name()` "canonical-query" (`pool.go:82-89`); the answer worker's start frame differs (ANSWER.md: `database` key,
  `/run/secrets/answer-db-password`, `fork-answer.v1` ready with `provenance`/`masked`). Tests drive a stub worker
  (`pool_test.go:63` picks protocol/name; `vision_sidecar/test_answer_stub.py` exists — check what it is).
  `Pool.Call` impact: `pool_test.go`, `internal/visioncanonical/admit.go` (`Call:108`, `CallAdmit:116`),
  `internal/forksettings/validate/validate.go` (`Call:173`, `Validate:197`) — they must stay unchanged (W0 §4.4:
  additive `Pool.Stream`).
- ANSWER.md drain/retirement: every terminal frame carries `retire`; the parent must not send to a retiring worker
  and must replace it. A ctx end mid-stream kills the worker (`ErrDeadline`). Event frames ≤ 16 MiB, terminal ≤ 64 MiB.
- `ErrForkChat` sites: `internal/dao/fork_profile.go:383-385` (text "fork-profile chats are served from Gate Q2 (lab
  refusal fork_profile_chat)"), `internal/service/chat_pipeline.go:73` (`forkGuard: dao.NewForkGuard(dao.ErrForkChat)`),
  `internal/service/chat_session.go:1162` (stream coded error). `AnyForkProfile` (`fork_profile.go:367`) reaches
  `NewForkGuard:394`, `NewChatPipelineService:68`, retrieval services, dify retrieval, agent tools.
- Callers: `ChatPipelineService.AsyncChat` (`chat_pipeline.go:215`) ← tests incl. `chat_fork_test.go:38,60`;
  `ChatSessionHandler.ChatCompletions` (`handler/chat_session.go:158`, routes `router.go:344`);
  `ChatSessionService.ChatCompletions` (`service/chat_session.go:1149`); `botService.ChatbotCompletion`
  (`handler/bot.go:50`, route `router.go:230`); `ChatChannelService.HandleIncomingMessage`
  (`service/chat_channel.go:238` ← `channels/bootstrap.go:252`); `OpenAIChatService.OpenAIChatCompletions`
  (`service/openai_chat.go:142`, route `router.go:350`). `updateSessionMessages` (`chat_session.go:1985`) ←
  `ChatCompletions`, `HandleIncomingMessage`. `buildSessionPayload` (`chat_session.go:1018`) ← five session
  responses (reload pass-through is W3/S4, out of scope here; do not design it beyond naming the interface).
- Tests: `GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-rc2 bash docker/go-lab-test.sh ./internal/forkquery/...`
  passes on main (do not use plain `build.sh` builds: a newer build.sh wipes the native cache on a version
  mismatch). A new worktree needs the empty mountpoints `.cache/`, `internal/binding/cpp/cmake-build-release/`, the
  empty file `ragflow_deps/cl100k_base.tiktoken`, and `LAB_RUNTIME_VISION=/home/jo/rf/ragflow_go/.runtime/vision`.
- `vision_sidecar/` is bind-mounted live into the lab app containers; W2d should need no sidecar change. If it does,
  name it explicitly as a separate item.
- Lab safeguards: D6 (`decisions.md`); no paid public-LLM graph building. Production (`/home/jo/rf/ragflow_p1`) is
  read-only reference.

## What the design must contain

1. **Impact checked** (first section): CodeGraph impact/callers for every symbol to be changed; Serena for
   `forkGuard` (method value) and pool consumers.
2. **Enumeration, its own section before any design**: every `ErrForkChat` test (the six in
   `internal/service/chat_fork_test.go` plus any other) with its fate — becomes a fork-branch test, or stays a
   refusal test moved to its caller (`OpenAIChatCompletions`, `ChatbotCompletion`, `HandleIncomingMessage`); and
   every writer/caller each new guard or refusal reaches.
3. **Slices**, each independently testable and reviewable, in order. Expected shape (change it if evidence says so):
   - A: `Pool.Stream` / `process.stream` (additive; retire handling; frame-size caps; ctx kill), answer `Start` frame
     type, config `fork_sidecar.answer.{workers,queue,timeout,max_rss_mib,endpoints}` + database block, startup
     wiring, `https` endpoint parse for the chat model (W1 note), stub-worker tests on the `pool_test.go` pattern.
   - B: the fork branch: raw body (`forkBody json.RawMessage`) from the handler, the route predicate, refusals of
     §6 before any write, refusals moved to the three callers with pins, turn start (§4.3: kb rows, tenant_ids,
     document scope, `Register` with deadline), the frame build.
   - C: the fork-only stream loop (§5.1) for stream, legacy stream and non-stream, and the persistence table §5.3
     (one `updateSessionMessages` with `persist` after `final`; the final answer, not concatenated deltas, is what
     is saved), handler write deadline/keepalive for long turns, client disconnect → worker killed, no write.
   - L30 text in `docs/develop/go_lab_rebase_prompt.md` (around :1529-1537) and any `ErrForkChat` doc text.
4. **The four W2c inputs, each decided with evidence** (`w2c_audit.md` §5, review N2, handover):
   - `Delegation.Documents` for answer mode (meta-filter expansion, `hard_doc_ids` fallback, pinned prior chunks):
     cover those paths or leave it nil, and say what each chunk-content shape S16-S25 then does.
   - The `restartChain` race: can answer mode run two identical S27 scrolls at once under one token? Fix or prove
     impossible.
   - S33 end to end (a music turn through `_detect_symbol_domains` → S27) as W2d's acceptance pin: how it is run.
   - Which delegation the worker's `settings.docStoreConn` reads register under.
5. **Pins**: before any pin, a table of input shapes × code paths, one pin per cell; name the mutation each pin
   must kill. Stream envelope numbers must stay number-preserving.
6. **Deviations and open risks**, each tagged regression vs pre-existing. Sizing: one answer worker; give the RSS
   cap source (W2a measurement) and the timeout source (production TCM turn time, read-only).
7. Verification commands per slice (the `go-lab-test.sh` form above; binary `--help` per changed mode after a build).

Keep it concrete: file:line anchors for every claim about current code. Mark unverified claims [I].
