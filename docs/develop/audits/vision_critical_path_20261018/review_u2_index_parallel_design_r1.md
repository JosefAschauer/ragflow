# Review r1: p5_u2_index_parallel_design.md v1 (commit ee210af26)

Reviewer: codex gpt-6.1-sol (profile: default), findings verified and extended by the invoking reviewer agent.
Tier: regular. Round 1 of max 2. Read-only: no ingestion, no runtime probe, tree unchanged (`git status` clean apart from pre-existing untracked dirs).

## Impact checked

CodeGraph initialized and up to date (codex ran `codegraph callers/callees/node/impact`; Serena for callbacks).
- `Runner.Run → run → indexRange → Sidecar.Index` (`runForkDocument` only non-test caller); `run` impact 44 symbols.
- `lookahead.take/admit/fail/stop` ← `run`; `fill/wanted/start` ← `take` and canonical completion; `overlapping` disables look-ahead.
- `ChildBudget.enter` ← `run`; `tryAhead` ← `fill`; `adopt` ← `take`; `budgetCall.leave` ← `fill/start`. `tryIndex` does not exist yet.
- `ProcessSidecar.Index`, `holdTenant`, `newGateway`, `checkSettingsGeneration` (also enrichment, VG).
- `forkindex.New` (index, enrichment, VG, abstention, lab tool); `Gateway.Compensate` ← `Index`, lab tool; `deleteJournalled`, `journalIntent`; `checkDelete` (Serena only, route table).
- `SQLStore.Ledger/CompleteRange/RecordObject`; `foldMetadata` → `forkPipelineResult` → `docState.apply`; `forkProgress.Step` → `OnComponentProgress` → `RecordLifecycle`/`MarkDone` (runProgress is mutex-guarded: concurrent Steps safe).
- `PurgeDocument`, `createEnrichmentRow`, `ResolveMarker`; `parse_chunk_id`, `TOCChunkID`, `checkTOCPoint`, `_build_toc`; `_encode_vision_units` → HF runtime client (one `/pooling` per image, `huggingface_retrieval_runtime.py:250-262`).
- `indexRange` calls `Sidecar.Index` once (`runner.go:744`): no per-range retry, so every compensation is followed by the run's failure and the document purge.

Enumeration verdict (Q1): ledger resume, fold, counts, Steps/progress, checkpoints, purge/sweep, enrichment row/marker, chunk ids (ordinals are `from_page:index`, task-local) are covered. Missed: head-canonical budget ownership (F1) and the TOC shared-id write order (F2).

## Findings

| # | UNIT | Sev | VERDICT | REASON | EVIDENCE | SCOPE | Status |
|---|---|---|---|---|---|---|---|
| F1 | §3.1-3.2 (O6/O7) head canonical | High | FIX | `take(d)` unchanged starts a missing or preempted head canonical with a nil grant while the run's single count already covers the frontier's index child: an uncounted GPU child, and exactly when the budget is full (tryAhead failed is why the canonical was not started ahead) | `lookahead.go:118-119` (start with nil grant), `:134-136` (preempted rerun, nil grant); design `:172`, `:195-196` ("or the head canonical while none is indexing") | dispatcher: a head canonical started while any index child is in flight takes a (blocking, non-preemptable) grant or waits for f = d; budget pins | VERIFIED |
| F2 | §1 O16, §3.5 I3 | Medium | FIX | "a point two siblings wrote is identical" is false: the TOC row deep-copies its range's last text row (dense vector, positions, other fields) and only overrides five fields, so equal TOC content gives equal id but different payloads; parallel completion makes the surviving row nondeterministic (today: range order decides) | `task_handler.py:1384-1396`; `toc.go:63-67` (id = content + doc_id); entries without `ids` admitted `toc.go:308` | decide the shared-id policy (Q5) on payload, not existence; pin with differing payloads | VERIFIED (collision needs identical TOC JSON incl. `ids`, so rare) |
| F3 | §3.5 I3 registry | Medium | FIX or DROP | The registry protects nothing observable and adds a lost-compensation race: no index retry exists, so a compensated attempt always ends in the run's failure and the doc_id purge; two siblings cancelled at the origin compensate concurrently, each sees the other's journalled id, neither deletes it ("the later compensation deletes it" has no defined "later") | `runner.go:744` (single `Index` call), `sidecar.go:341`, design `:263-268`, `:6`-row "shared id" | prefer deleting I3 (AGENTS.md: no complexity without a consumer); if kept, remove an attempt's ids from the registry under one mutex at its compensation | VERIFIED (code), race SUSPECTED until the registry exists |
| F4 | §2, §8 C0 | High | FIX | C0 cannot decide the branch as written: overlap of two index **steps** (from ingestor step lines) is not overlap of their `/pooling` loops (~50 s start, ~13 s embed, 25-35 s render outside the loop, design's own table), so a mixed window reads near the single-client gap and biases to branch B; the control is a different document (the large run's units) and a different session; with 2 clients a halved gap only shows f_rt <= 0.5, it does not measure f_rt (C1's p_eff = min(children, 1/f_rt) needs it) | design `:133-139`, `:348`, `:350` | C0: per-child `/pooling` phase timestamps from the sidecar/ingestor side; a same-session solo pass of the same documents as control; restrict the merged-gap window to both-in-loop; record host CPU (client and runtime share it) and discard windows with a non-lab client; use 3 clients (vision_slots 3) if f_rt below 0.5 must be resolved | VERIFIED (design logic) |
| F5 | §8 C2 / C0 runtime safety | Low | FIX (text) | codex rated this High; downgraded: C2 is v3.2's already-reviewed R-C workload, and the lab-wide vision lease bounds concurrent runtime clients at `vision_slots` (3, the live config), the same bound as normal lab ingestion. Missing: the design does not state that bound, nor an abort if a non-lab client appears in the runtime log during C0/C1/C2 | `sidecar.go:222-223` (lease), design `:342`, `:351`; hard fact: production runtime is read-only beyond normal lab ingestion | §8 text: client bound = vision_slots, abort/discard on foreign clients | VERIFIED |
| F6 | §7 grant/promotion pins | Medium | FIX | With B = 3, one run, a frontier index (run count) and one grant, a `tryAhead`-twin `tryIndex` admits a third (1 run + 1 + 1 = 3 <= 3); the pins demand it waits, so a correct implementation fails them, and the promotion mutant is not killed | `budget.go:91`; design `:319-320` | fixtures: B = 2, or name the third holder (a look-ahead grant) | VERIFIED |
| F7 | §3.2, §6 over-B excess | Medium | FIX | The excess is called "transient, as today's victim == nil": today it lasts until a cancelled look-ahead is reaped; with non-preemptable index grants it lasts an index step (55-412 s in r1, up to IndexBudget). Not hidden (it is counted) but mislabelled; B is the GPU sizing | `budget.go:51-64`; design `:200-203`, `:300` | §3.2/§6 wording + what the over-B measurement must show (duration, GPU memory max) | VERIFIED |
| F8 | §3.1, §3.4, §6 "frontier's call proceeds" | Low | FIX | "start in range order" holds only at dispatch: each child enters `Index` (admission FIFO, vision lease poll) from its own goroutine, so range d+1 can queue ahead of the frontier; no cycle (running children always release), but §6's "the frontier's call proceeds" and the start-order pin are not guaranteed | design `:174`, `:302`, `:316`; `sidecar.go:212-223` | define "start" as the dispatch event in pins, or hand the admission enqueue to the dispatcher in order | VERIFIED (design text), no deadlock found |
| F9 | §3.4 leases, cross-run | Medium | NAME | Only sibling starvation is named; a large run alone (B = 5) can hold all 3 vision slots for hours, and with the unfair poll an ordinary document's index can wait up to VisionWait = IndexBudget and fail `ErrVisionRuntimeBusy` — against v3.2's goal of ordinary documents beside a large run | `sidecar.go:87`, `:222-226`; design `:245-248`, Q8 | §6 failure row + C2 pass line on ordinary docs' lease waits; operator choice, not a new cap | SUSPECTED (magnitude) |
| F10 | §3.1 `ahead == nil` | Low | FIX | The dispatcher is specified on `ahead.take/admit/fail`; `lookahead` returns nil for no lock, no budget, K <= 1, slots 0 and overlapping plans (and the code default K is 1), where there is no origin/pool object and the canonical runs inline; only the overlapping case is specified | `lookahead.go:83`; `fork_sidecar_config.go:357` (`CanonicalParallel: 1`) | state: `ahead == nil` keeps today's sequential loop | VERIFIED |
| F11 | §2 Branch A bound | Low | FIX | "25,395 units in 7,991 s" uses `f9478b05`'s lab chunk count, not production's unit count; r1's `/pooling` count is about 29,712 + 12 x 102 = 30,936, giving about 0.26 s; direction unchanged | v3.2 `:680-682`; design `:150` | §2 numbers | VERIFIED |
| F12 | §0, hard facts | Low | FIX | Lab `vision_slots 3, index_slots 3, canonical_parallel 2, canonical_lookahead_slots 1` is now verified (live config `/home/jo/rf/config_go/service_conf.go-lab.yaml`); the design still says unverified | design `:51-53`, `:428`, Q8 | §0 | VERIFIED by invoker |

## Citation checks (Q4)

Correct: `runner.go:282-293, 301-408, 349-363, 387, 395-398, 399, 409-454, 417, 421, 425, 429, 433, 439, 443-453, 481-497, 711-713, 733`; `lookahead.go:54, 94-103, 110-147, 116, 151-155, 164-234, 238-248, 259, 282-285, 294-317`; `budget.go:14-15, 44-73, 51-64, 86-97, 102-108`; `sidecar.go:212, 222-231, 237, 253, 260, 264-279, 281-344, 284, 329-333, 334-340, 341, 360-378`; `metadata.go:22-31`; `store.go:62`; `state.go:217-236, 252-286, 308-331`; `fork_document.go:111, 126-127, 141, 227-230, 255-258, 265-276`; `progress_sink.go:161-178`; `runner_test.go:387-420, 467-476`; `golabegress/main.go:50-59, 83`; production `task_executor_limiter.py:20`, `task_executor.py:268-279, 2124-2131`, `server.py:51-60, 186-187, 276-278`.

Wrong or imprecise:
- `toc.go:63-67` "TOC id sha256(content + doc_id)": the code is **xxh64** (`TOCChunkID`).
- `fork_sidecar_config.go:356`: `VisionSlots: 1` is at **357**.
- `checkSettingsGeneration :414-426`: function starts at **415**.
- `lookahead_test.go:715` (`Progress`): **716**; `lookahead_test.go:705-757`: function starts at **706**.
- `chunk_identity.py:18-36`: the hash is built at **33-38**.
- `task_executor.py:2295` (TOC): the active path is `task_executor_refactor/task_handler.py:_build_toc` **1337-1399**.
- Production `server.py:373-392` for `/pooling`: image encode at **420**, response **423**, batch encode **333-352**.
- Suspected request shape (design `:44`, "posting loop not read"): confirmed one request per image, `huggingface_retrieval_runtime.py:250-262`.

Regression recomputed from r1 `steps.tsv`: t = 57.4 + 0.702 x chunks, R^2 0.997, index sum 26,715 s, min 55.0, max 411.8, 29,712 chunks (VERIFIED). The 0.58 s gaps and 6 % GPU samples are not retained raw in the repo and were not reproduced.

## Verdict

**SHIP WITH FIXES** for the design as a plan; I1-I3 must not start before F1, F4, F6 are folded and C0 is redesigned. Codex's verdict was DO NOT SHIP, driven by F1-F5 as it rated them; after verification F5 is Low and F2 Medium, and F1/F4/F6 are fixable in the text without restructuring the design.

Remaining risk (regression vs pre-existing): F1, F3 race, F7, F8, F9 are regressions the design introduces; the TOC duplicate-id double count in `out.ChunkCount` (`runner.go:445-447`) is pre-existing (goes to the register, not this loop). Deadlock freedom of the grant wait + admission FIFO was argued (no running child waits on a grant) but can only be pinned once I1/I2 exist (astra pass I6 as planned).
