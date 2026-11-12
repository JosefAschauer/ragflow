# Design: several index steps of one large document in flight (P5 U2, operator Q7, 2026-11-12, v2.1)

Operator Q7 of the adaptive admission design (`p5_u2_fewer_workers_design.md` v3.2, "design it now", 2026-11-12).
v2.1 folds round 2 of the sol review (appended to `review_u2_index_parallel_design_r1.md`, `9246f0cd8`, SHIP WITH
FIXES; the operator chose "fold, no third round", so the fixes are **binding on the C0 setup and the code review**,
list at the end): F1 (a taken call is non-preemptable), F2 (TOC forwards serialised per id, ownership read at
delete time), F4 (the `/pooling` loop bracketed by the sidecar's batch progress lines), N1 (the pin's second
holder), N2 (the grant wait wakes on the run's own completions), N3 (V4's removal of `lookahead.go:83`'s
large-source test is a precondition of I1), the K = 2 pacing, Q9's ticket named with TTL and renewal.
v2 folds the sol r1 review of v1 (`review_u2_index_parallel_design_r1.md`, `e935dfb96`, SHIP WITH FIXES as a plan;
F1-F12, disposition at the end): the head canonical counted in the budget (F1), the TOC shared-id write order
(F2), the registry dropped (F3), C0 redesigned with its runtime bound and abort (F4, F5), the grant fixtures (F6),
the over-B excess named for what it lasts (F7), range order at dispatch only (F8), the cross-run lease starvation
named (F9), `ahead == nil` (F10), the branch-A bound (F11), the lab values verified (F12), the citations corrected.
Design only: no code, no lab, container or config change, no commit by the designer. Lines cited are those of the
tree at `623db25bc`. Read-only probes of the lab and of production's shared Jina runtime ran under `timeout`.

**Builds on v3.2 and does not re-invent it.** Memory safety of concurrent children is the admission's job
(`Admit`, reservation, cold/warm, section 3 of v3.2); this design adds nothing to the memory rule and consumes it:
every index child of a run is one more child the admission sees, warm from range 1 on. Without the admission
(today's deployed exclusive run) this design must not run a large document's index steps concurrently: nothing
would bound their memory but the OOM killer. Sequencing is operator question Q1.

## Proposal in one paragraph

The runner's index loop (`runner.go:409-454`) becomes a dispatcher: index calls still **start** in range order, but
they no longer wait for the previous range's index to finish; they **complete in any order**, and the one piece of
the run that is order-dependent, the metadata fold, is applied at the **frontier** (the lowest range not yet
complete) in range order, which the fold's own pin already proves equal to the sequential application. How many
index children a run has in flight is not a number this design picks: it emerges from the existing structural
bounds, the child budget B (each index child beyond the run's head counts one, exactly as a look-ahead canonical
does today, `budget.go:86-97`), the lab-wide vision-lease and tenant-lock slots (one each per index call,
`sidecar.go:222-223, 253`), and the admission's reservation (v3.2). The honest ceiling is **not** in the runner:
one index step is a sequential loop of about one request per vision unit against production's shared Jina
runtime, which is a single synchronous uvicorn worker (`ragflow_p1/docker/jina_runtime/server.py:276-278`);
GPU utilisation during that loop is low (about 6 % of 2-second samples), so the per-request time is SUSPECTED to
be mostly non-GPU work, split between the child and the runtime in a proportion **this session could not
measure** (only one client ever hits the runtime in 24 h of its log). The design therefore prescribes that
measurement (C0, section 8) **before** the code is written: if the runtime's own service time is the 0.6 s, parallel
index children gain nothing and the lever is request batching or the runtime (production-owned); if the client's
turnaround is most of it, parallel children gain up to the runtime's saturation. Size: about two weeks after v3.2's
V4 lands, plus C0 (one day, no code) first.

## 0. Hard facts verified this session

| Fact | Evidence |
|---|---|
| r1 `69f1d25c` (102 ranges of 12 pages, 270,257,515 B): canonical steps Σ 8,021 s (mean 78.6, min 59.4, max 120.4), index steps Σ 26,715 s (mean 261.9, min 55.0, max 411.8), serial wall 34,736 s, 29,712 chunks; index child HWM max 3,394 MiB | `p5_u2_exclusive_runs/r1_69f1d25c/{steps.tsv,result.json}` (read-only), scratch `idx_regress.py` |
| **Index step time is linear in the range's chunk count**: `t = 57.4 s + 0.702 s × chunks`, R² 0.997 over 102 ranges (9 chunks 55.0 s; 513 chunks 411.8 s). Canonical time is not (R² 0.03) | the same regression |
| Live run `99569ec4` (same class, exclusive binary, 08:17-09:12Z today): in every interval between two index-end lines, production's Jina runtime (`jina-hf-runtime`, 172.18.0.3) sees **no request for the first ~117-140 s** (the canonical step ~80 s plus the index child's start), then `/embed` **n ≈ 13-17 = ⌈chunks/16⌉ + 1** over ~13 s (0.8 s per 16-text batch), then `/pooling` **n ≈ chunks + 12** (259 for 247 text points, 262 for 231, 192 for 180) one request every **0.57-0.61 s median** over ~120-163 s, and the step ends ~10 s after the last request | `docker logs -t` of the runtime and the lab ingestor (read-only), scratch analysis of 2,783 requests across 11 steps |
| The only client of the runtime in the last 24 h is the lab's egress forwarder (172.18.0.16, `golabegress`): 42,617 `/pooling` + 14,148 `/embed`; 14 requests from 172.18.0.14; **no minute with two active clients**, so no window exists that separates the runtime's service time from the client's turnaround | the same log, 56,784 lines |
| GPU utilisation while the live index child ran its `/pooling` loop: 30 samples at 2 s, mean ≈ 6 %, 20 of 30 at 0 %, max 53 %; GPU memory 16.4-16.5 GiB used | `nvidia-smi --query-gpu=utilization.gpu -l 2` (host, read-only) |
| The runtime: `HF_RUNTIME_MAX_BATCH_SIZE=1`, bf16, cuda; a list of texts is encoded one by one (`_batched`, `server.py:186-187`); every endpoint calls the encoder **synchronously** from an `async def` handler in a single uvicorn worker (`server.py:276-278`), so requests from any number of clients serialise there | `docker inspect`, `/health` (`batch_size 1`), `server.py` (read-only) |
| Text embedding in the index child: batches of `EMBEDDING_BATCH_SIZE` 16 (`vendor/rag/svr/task_executor.py:2412-2414`, `common/settings.py:558`) through `OpenAI_APIEmbed` to `/embed` (`embedding_model.py:1385`); the text sparse vector is encoded **in the child** (`task_executor.py:2444`, `mdl.encode_sparse` in a thread) | the files |
| Vision units are rendered by a single-use grandchild (`task_executor.py:1025-1060`) and encoded in batches of `vision_batch_size` (default 8, `:564-571`) by `_encode_vision_units` (`:1531-1545`); the client posts **one `/pooling` request per image** inside a batch (`huggingface_retrieval_runtime.py:250-262`, `encode_visual_pages`: a loop over `images`, one `_request_json` each) | the files, the request counts |
| Lab live config (verified by the main agent, r1 F12): `index_slots 3`, `vision_slots 3`, `canonical_parallel 2`, `canonical_lookahead_slots 1`, `canonical_lookahead_children 5` | `/home/jo/rf/config_go/service_conf.go-lab.yaml:76-82` (re-read by the designer) |
| The TOC row of a range deep-copies the range's last row carrying a dense vector (`toc_source_row`) and overrides five fields; its id is xxh64(content + doc_id) (`task_executor_refactor/task_handler.py:1389-1394`; Go `toc.go:63-68` `TOCChunkID`, xxh64) | the files |
| The runner indexes in range order: `runner.go:395-398` (comment), the loop `:409-454`; `lookahead.next` is the index position (`lookahead.go:116`), the window `next+1 … next+parallel-1` (`:242`); `started[j]` set in `start` (`:259`); `take` `:110-147`, `fill` `:164-234` | the files (the brief's "take/fill :113-145" is an offset only) |
| `ProcessSidecar.Index`: shared exclusion `sidecar.go:212`, vision lease `:222-231` (`Shared(ctx, max(VisionSlots,1))`), tenant lock `:253` → `holdTenant :360-378`, gateway `:264-279`, `CallIndex :281`, stop + compensation `:282-344` | the file |
| `ChildBudget`: a run counts one from `enter` (`budget.go:44-73`, `runner.go:399`), a look-ahead call one more (`tryAhead :86-97`); an entry over B cancels the newest uncancelled look-ahead (`:51-64`) and breaks when none is left | the file |
| Lab `EmbeddingBatchSize` 16, `DocBulkSize` 4 (`fork_document.go:126-127`); B = `CanonicalLookaheadChildren` (`:141`); `IndexSlots`/`VisionSlots` from `fork_sidecar` (`:111`), code defaults 1 (`fork_sidecar_config.go:357`), `CanonicalParallel` code default 1 (so the look-ahead is nil by default, `lookahead.go:83`) | the files |
| Production: `MAX_CONCURRENT_TASKS` default 5 per executor (`task_executor_limiter.py:20`); a hard failure cancels the document's sibling tasks (`task_executor.py:268-279`, `cancel_all_task_of`); metadata is merged per task under a document lock in finish order (`:2124-2131`); document progress is the mean over rows (enumeration §6) | read-only |

Not recomputed by this session: the 6.38 GiB composite during index steps and production's 7,991 s wall (cited
from v3.2). The 0.58 s gaps and the 6 % GPU samples are scratch analyses of live logs, not retained in the repo
(r1 review); C0 re-measures both under its own discipline.

## 1. Enumeration: everything that reads or writes in range order (first deliverable)

Impact run first: `codegraph callers` for `Runner.indexRange` (one caller, `run :429`), `CompleteRange` (`run
:433` and the three stores), `foldMetadata` (`run :452` + its pin), `ProcessSidecar.Index` (29: the entries' tests
and `indexRange`), `Runner.Run` (`runForkDocument` only, non-test), `holdTenant` (`Index :253`), `lookahead.take`
(`run :417`), `lookahead.admit` (`run :425`), `Gateway.Compensate` (`Index :341`, the lab tool, tests),
`PurgeDocument` (the sweep and the pre-run purge); `codegraph impact Runner.run` (44 symbols: `Run`, the
large-source, runner, vision, exclusion-entries and budget tests). Serena `find_referencing_symbols`: `Progress`
(`Run`, `run`, one look-ahead test), `IndexAttempt` (`indexRange`, `Index`, `holdTenant`, `collectionReady`,
`newGateway`, `checkSettingsGeneration`, `Enrich`, `VisualGraph`, every test fake). Read: the files cited below.

### 1.1 Order-dependent by construction (must change)

| # | Reader / writer | Where | What depends on the order | Disposition (section 4) |
|---|---|---|---|---|
| O1 | the index loop | `runner.go:409-454` | range i's index starts after range i-1's index returned; `rangeError` of the first failure returns | dispatcher: start in range order, complete in any order |
| O2 | `lookahead.next` and `wanted` | `lookahead.go:54, 116, 238-248` | the canonical window is anchored on the **index position**: `take(i)` sets `next = i`; with several index calls in flight "the index position" is no longer one number | anchor on the **dispatch position** d (the next range to start indexing); the frontier f ≤ d plays no part in the window |
| O3 | `lookahead.admit` (origin gate) | `lookahead.go:151-155`, `runner.go:425` | "no further index starts after the origin" is checked once per loop iteration | checked by the dispatcher before every start; in-flight siblings are cancelled on the origin (section 3, unit I1) |
| O4 | `lookahead.fail` / `stop` | `lookahead.go:294-317`, `runner.go:403-408` | the origin cancels the pool (look-ahead canonicals); an index in flight runs under `ctx`, not the pool (design v3 D2: "an index call already running is not cancelled and finishes") | index children run under a run-scoped **index pool** context, cancelled on the origin (prod's sibling cancel); each cancelled child compensates (section 3) |
| O5 | the metadata fold | `runner.go:451-453`, `metadata.go:22-31`; L21 | `E_i = update_metadata_to(delta_i, E_{i-1})` in range order; not commutative (scalars: earlier wins; lists: order) | per-range deltas buffered; folded at the frontier in range order (same function, same order, same result; pin `TestFoldEqualsApplyingEachRangeInTurn`) |
| O6 | `ChildBudget` | `budget.go:44-73`, `runner.go:399-400` | a run counts **one** GPU child: "its head canonical or index call, in turn" (`:14-15`); a second index child in flight is uncounted | every index child beyond the run's one count holds a budget grant (non-preemptable, section 3 unit I2) |
| O7 | the child budget's `adopt` | `budget.go:102-108`, `lookahead.go:121` | adopting a look-ahead call hands it to "the run's count", which assumes the run has one in-flight call | the run's count covers the frontier's call; every other in-flight call (look-ahead canonical or index) holds a grant |
| O8 | `progress.Total` / `Step` | `runner.go:387, 421, 439`; `fork_document.go:227-230`; `progress_sink.go:161-178` | `Total` = 2 × ranges once; `MarkDone(name)` keyed by step name (order-free); **lifecycle rows** (`RecordLifecycle`) are written in emission order | unchanged mechanism; the lifecycle row order changes to completion order (operator Q6) |
| O9 | `Store.CompleteRange` | `runner.go:433`, `store.go:62` | per ledger row by id; today one at a time in range order | unchanged call, completion order; the ledger's `progress` column never read for resume (enumeration §3) |
| O10 | counts | `runner.go:443-450` | sums; commutative | summed under the dispatcher's mutex |
| O11 | `DocEnabled` / live `Status` | `runner.go:711-713`, `state.go:217-236` | read live per index call at insert time; order-free in production (each task reads its own) | unchanged; the pin that consumes fake statuses by call order (`TestRunnerReadsAvailabilityPerRange`, `runner_test.go:467-476`) becomes keyed by task id |
| O12 | the settings fence | `sidecar.go:237, 260`; `checkSettingsGeneration :415-426` | per index call under the tenant lock; order-free | unchanged |
| O13 | the vision lease and tenant lock | `sidecar.go:222-231, 253, 360-378` | one slot each per index call for the call's life; today a run holds at most one of each | each in-flight index child holds one of each; with 1 slot the siblings serialise at the lease (no gain, no cycle: a holder never waits on its run) |
| O14 | the gateway per attempt | `sidecar.go:264-279`; `forkindex` `New` | one loopback gateway per index call, keyed by the attempt (task id); admits only the attempt's rows, objects and unit ids | unchanged; several gateways of one document live at once (one listener each) |
| O15 | compensation | `sidecar.go:329-344`; `state.go:252-286, 308-331` | deletes **this attempt's journalled ids** in the text and vision collections, removes its put objects, restores its checkpoint; skipped on a lost lease (the purge owns it). `indexRange` calls `Index` once (`runner.go:744`): no per-range retry exists, so **every compensation is followed by the run's failure and the doc_id purge** | unchanged per attempt; siblings' id sets are disjoint (O16), so concurrent compensations never touch each other's points; no registry (r1 F3) |
| O16 | identities across ranges | chunk id = xxh64(text + doc_id + positions + ordinal) (`chunk_identity.py:33-38`; the ordinal is `from_page:index`, task-local); vision page-unit id doc + page; TOC id xxh64(content + doc_id) (`toc.go:63-68`; `task_handler.py:1389-1394`); object keys follow chunk ids (enumeration r1) | for non-overlapping PDF ranges the sets are disjoint except a TOC row whose **content** equals a sibling's: equal id, **different payload** (the row deep-copies its own range's last text row: dense vector, positions), so today range order decides which survives and under concurrency completion order would (r1 F2). Reachability: the TOC JSON carries the range's own chunk ids (r1: "collision needs identical TOC JSON incl. `ids`"), which non-overlapping ranges cannot share, so it needs two ranges whose TOC has no `ids` and identical text. Text-born formats without positions run as one sentinel range: never parallel | section 3.5: a write-order rule for the one shared id, no registry |
| O17 | the pre-run purge and the sweep | `runner.go:349-363`; `fork_document.go:302-360` | purge by doc_id of every prior row; the sweep purges FAILED/STOPPED runs with ledger rows | unchanged: the backstop for everything compensation cannot do (lost lease, drain failure) |
| O18 | resume | enumeration §3 | none: any prior row → purge → range 0 | unchanged |
| O19 | `Output` and `docState.apply` | `fork_document.go:255-258`, `forkPipelineResult :265-276` | absolute counts and the folded delta after `Run` returns | unchanged |
| O20 | the admission (v3.2) | `Admit` at `sidecar.go:212` (today `Shared`) | per child; range 0's children are **cold** (alone), from range 1 warm | consumed: index children of range ≥ 1 are warm takes; concurrency starts at range 1 by construction |
| O21 | the exclusion of the deployed binary | `runner.go:282-293`, `exclusion.go` | a large run is exclusive; every child of it shared | goes with v3.2 (its section 2); this design does not reintroduce it |

### 1.2 Tests that pin order (become broken pins, not behaviour changes)

`TestRunnerIndexesEachRangeAndFoldsMetadata` (`runner_test.go:387-420`: `completed` in range order, index attempts
in range order); `TestRunnerReadsAvailabilityPerRange` (`:467-476`: fake statuses consumed by call order);
`TestRunnerHoldsTheGateAroundALargeSource` / `TestRunnerReadsASmallSourceWithoutTheGate` (`large_source_test.go`,
exact canonical/index interleaving); `TestGatedSourceRunsTodaysInterleaving`; the look-ahead pins that assert
"index in range order" and "no second index after an origin" (`lookahead_test.go:705-757` and the window pins);
`TestVisionSlotsAdmitConcurrentRanges` (`index_slots_test.go`, the only concurrent-range pin, at the `Index` level);
the recorded manual pins (`record_manual_test.go`). Each is listed with its replacement in section 7. **Pre-existing,
for the lab's bug rows (r1 remaining risk):** `out.ChunkCount` adds every range's `indexed.TOC.ChunkNum`
(`runner.go:445-449`); two ranges whose TOC rows share an id store one point and count two. Not this design's; the
row is recorded here and goes to the register, not into this loop.

### 1.3 Order-free already (verified)

Object inventory before store (`canonicalRange :481-497`, per range; unique on doc, bucket, key, `task_id`
first-wins and unread); the LLM cache (keyed by model and prompt); the vision settings record (written by the first
vision range under an exclusive tenant hold, read by `collectionReady`); the per-call Docling workdir
(`canonicalWorkdir`); model configs (once per run); the enrichment row (after `Run`).

## 2. What serialises index work today, and where the 262 s go

**Serialisation today, in order of strength.**

1. The runner: one index call at a time per run (O1). This is what the design removes.
2. The run-level exclusive of the deployed binary (O21) and the memory it stands for: goes with v3.2; the admission
   then decides per child whether a second index tree fits beside the first (an index tree is about 6.4 GiB
   composite minus the Go process's share, v3.2 section 4; two trees plus a canonical tree is a v3.2 reservation
   question, not a cap).
3. The vision lease and the tenant lock: `vision_slots` and `index_slots` (lab reportedly 3, code default 1). With 1
   slot the siblings of one run serialise at the lease: parallel index gains nothing with the default and this design
   does not change the slots.
4. The child budget B (lab 5): GPU children per process. With five runs in flight each counting one, B leaves no
   grant for a second index child; alone, a large run can hold B−1 extra children. B is the operator's GPU-memory
   sizing (0.6-1.65 GiB of GPU per sidecar child, concurrency design); it is reused, not re-sized here (Q7).
5. The lab's egress forwarder (`tools/golabegress/main.go`): **not** a serialiser. It is a TCP forwarder with one
   goroutine per accepted connection and `io.Copy` both ways (`:50-59, 83`); every `requests.post` is its own
   connection. It adds a hop, never a queue (verified so that C0 cannot read a lab-owned queue as the runtime's).
6. **Production's Jina runtime** (the lab shares it): one worker, synchronous handlers, batch size 1. Every request
   from every index child of every run queues there. This is the ceiling once 1-4 are out of the way.

**Where one index step goes** (r1 regression plus the live request stream; the step is `t = 57 s + 0.70 s ×
chunks`):

| Phase | Seconds (a 247-chunk range) | Evidence | Parallelisable across index children? |
|---|---|---|---|
| child start, imports, model loads (the sparse encoder is in-child), gateway, Qdrant readiness | ~50 (no runtime request until +131 s of a 334 s interval whose canonical took ~80 s) | request stream, `first_at`; regression intercept 57 s | yes: CPU in the child (one `docker stats` sample showed the ingestor at ~200 % of 8 cores while the runtime idled; one sample, phase unknown), memory by the admission |
| text embedding, 16 texts per `/embed` request | ~13 (17 requests at 0.8 s) | request stream | serialises at the runtime; small |
| render of 12 pages (grandchild), region extraction, sparse encode | ~25-35 (between the last `/embed` and the first `/pooling`; one ~25 s gap inside most steps) | request stream (`max_gap` 18-25 s once per step) | yes: in-child |
| **vision encode: one `/pooling` request per unit, ~chunks + 12 units** | **~150 (259 × 0.58 s)** | request stream; GPU busy ~6 % of samples | **only until the runtime saturates**; the split of the 0.58 s between the runtime's service time and the client's turnaround is UNMEASURED (no two-client window exists in the log) |
| Qdrant insert, checkpoint, TOC, gateway stop | ~10 (after the last request) | request stream | yes |

So about 60 % of an index step is the per-unit `/pooling` loop and about 35 % is in-child work that any
concurrency hides. The brief's hypothesis "the GPU encoder single process is the bottleneck" is **half right**: the
runtime is the serial resource, but its GPU is nearly idle; what the 0.58 s is made of decides the gain:

- **Branch A (client-bound):** the runtime's service time per `/pooling` request is a fraction f_rt of 0.58 s and
  the rest is the child's turnaround (JPEG/base64 of the unit, the multivector JSON response of hundreds of tokens
  × 128 floats, client-side pooling and autocrop, `requests` overhead through the egress forwarder). Then p index
  children reach p × (1/0.58) units/s until the runtime saturates at 1/(f_rt × 0.58). Production's 7,991 s for the
  same book with up to five range tasks on the same runtime (v3.2 hard facts; prod's per-unit request shape
  SUSPECTED equal) bounds the runtime's service time from above at roughly 0.26 s per unit (r1's `/pooling` count
  is about 29,712 chunks + 12 × 102 pages = 30,936 units; 7,991 s / 30,936 = 0.26 s each if the runtime were the
  only cost; r1 F11), so **the lab's gain from parallel index children would saturate at about two to three
  children**, which is also where B, the slots and the admission's memory put it.
- **Branch B (runtime-bound):** the runtime's own time is ~0.58 s (the Qwen2.5-VL image processor on the CPU, the
  `torch.cuda.empty_cache()` after every single-item batch, the JSON encoding of the multivector, all inside the
  synchronous handler; `/pooling` image encode at `server.py:420`, response `:423`, batch encode `:333-352`). Then
  parallel index children gain only the in-child 35 % (about 1.5 ×) and the lever is the **request**, not the
  runner: several units per `/pooling` request (the client posts one request per image although it batches 8,
  `huggingface_retrieval_runtime.py:250-262`), a runtime batch size above 1, or a second runtime worker or instance.
  Those last two are production settings (`HF_RUNTIME_MAX_BATCH_SIZE=1` is a memory-discipline choice,
  `server.py:51-60`): outside the lab's authority, operator question Q3.

C0 (section 8) decides the branch before any code: two or three documents' `/pooling` loops on the runtime at
once, the loop phases read per child from the lab side, the merged gap from the runtime's log only while every
client is in its loop. Nothing in this design is built until C0's number exists.

## 3. Mechanism

### 3.1 The dispatcher (unit I1)

`Runner.run` keeps everything before the loop (`:301-408`) and replaces the loop with:

- **Dispatch position d** (next range to start indexing) and **frontier f** (lowest range not yet complete), both
  under one mutex with the per-range state `{canonical taken, index started, index done, result, metadata, err}`.
- **Dispatch loop** (the run's goroutine, in range order): for d = 0 … n-1: `chunks, metadata := ahead.take(d)`
  (blocks on the canonical, the window moves with d; **the head canonical is counted**, r1 F1: when `take(d)` must
  start range d's canonical itself, because no look-ahead ran it or the look-ahead was preempted, `lookahead.go:
  118-119, 134-136`, and an index child of this run is in flight, that canonical is one more GPU child beyond the
  run's count, so the dispatcher first acquires a **blocking, non-preemptable grant** for it (released when the
  canonical returns), exactly as for an index child; with nothing in flight (f = d) the run's own count covers it as
  today. **The taken call is non-preemptable (round 2 F1):** `take(d)` decides under `a.mu` whether it starts the
  head itself (`lookahead.go:119`) or reruns a preempted look-ahead (`:136`), so the dispatcher cannot know
  beforehand; therefore `take` changes in one place: **`adopt` converts a kept grant into a non-preemptable one**
  (with an index child of the run in flight the grant is kept, section 3.2, and from `adopt` on no entry over B can
  cancel it), and a call that `take` must start or rerun itself is started **only with a grant the dispatcher hands
  to `take`** (`take(d, grant)`; the dispatcher acquires it before calling `take` whenever an index child of the run
  is in flight, and `take` releases it unused when the look-ahead already ran the range). So no GPU child of the
  run is ever uncounted and no taken call is ever preempted: round 2 F1's counterexample (an entry cancelling a
  taken look-ahead while index d−1 runs, the rerun uncounted) cannot occur); emit the canonical Step;
  `ahead.admit()` (origin gate); **acquire an index grant** (section 3.2); start `indexRange(d)` in a goroutine
  under the **index pool** context (a child of the run context, cancelled on the origin); d++. **The grant wait's
  condition (round 2 N2)** is "a grant is available **or** the run has nothing in flight (f = d)", re-evaluated on
  every budget change **and on every completion of this run's own children**: when the frontier's index completes
  and nothing of the run is in flight, the next call starts on the run's own count without any budget counter
  having moved; a budget-only wake would leave B runs, each waiting for a grant with its frontier complete, stalled
  until an unrelated run ended. The leases and the admission are taken inside the child's `Index` as today, after
  the grant, so the lock order stays run lease → gate → budget grant → admission → vision lease → tenant lock (L26
  as amended by v3.2 section 3.6, where the budget grant is already the look-ahead's place before the child
  admission). **"Range order" is the dispatch order only** (r1 F8): each child enters
  `Index` from its own goroutine, so at the admission's FIFO and the leases' polls range d+1 may be queued or
  admitted ahead of range d; nothing depends on it (a running child never waits on its run) and no pin asserts it.
- **`ahead == nil`** (no look-ahead lock, no child budget, K ≤ 1 which is the code default, C = 0, an overlapping
  plan, **or today a source above `largeSource` 128 MiB**: `lookahead.go:83`, `large_source.go:30`; r1 F10, round 2
  N3): **today's sequential loop runs unchanged** (`runner.go:413-416` inline canonical, one index at a time, no
  pool, no dispatcher). The dispatcher exists only where the look-ahead does. **Precondition of I1:** v3.2 V4
  removes the `doc.Size > largeSource` test from `lookahead.go:83` (v3.2 sections 2 and 3.5); it is implemented on
  branch `lab/u2-admission` at `1f748e0f5` ("U2 V4 wire the child admission into every entry, Run, the look-ahead
  and the error mappings"; its diff drops the test), **not yet merged**. Without it the dispatcher is inert on this
  design's own target class (r1's 270 MB document) and C1 would measure the sequential loop. A pin with a source
  above `largeSource` and a look-ahead (section 7) guards it. An overlapping plan still never has two index
  children.
- **Completion** (the child's goroutine, any order): on success `CompleteRange(i)`, the index Step, counts summed,
  `metadata[i]` stored, `done[i] = true`, the grant released; then **advance the frontier**: while `done[f]`, fold
  `metadata[f]` into `out.Metadata` (same `foldMetadata`, same order) and f++. On error: record the **origin** (first
  error only, as the look-ahead's `fail`), cancel the index pool and the look-ahead pool, release the grant.
- **End**: the dispatch loop, after d = n, waits for f = n or the origin. On the origin the run waits for every
  index child to return (cancelled children compensate inside `Index`, section 3.3), then returns
  `rangeError(origin range, origin error)`. `ahead.stop()` and `leave()` stay deferred as today.

Why start in range order and not "whichever canonical is ready": the look-ahead window is defined on one position;
anchoring it on d keeps `wanted` (`lookahead.go:238-248`) and every window pin as they are, with `next := d`. The
cost is nil in practice: canonicals finish in order anyway (one head, K-1 look-aheads behind it).

### 3.2 Index grants in the child budget (unit I2)

Today a run counts one child in B for "its head canonical or index call, in turn" (`budget.go:14-15`). With
several index children in flight, the run's one count covers **the frontier's index call** (or the head canonical
while none is indexing); every other in-flight index child holds a **grant** taken with a new `tryIndex`, the twin
of `tryAhead` (`:86-97`) with one difference: an index grant is **not preemptable**. An entry over B (`enter :51-64`)
still cancels look-ahead canonicals (cheap: the range reruns as the head) and never an index child (expensive: a
compensation, and a rerun of a range whose canonical result is still held). When no look-ahead is left to cancel the
budget is exceeded, as today's `victim == nil → break` case, **but for longer** (r1 F7): today the excess lasts
until a cancelled look-ahead is reaped (seconds); with non-preemptable index grants it lasts the rest of the
index step those grants belong to (55-412 s in r1, bounded by `IndexBudget`), and it is bounded in size by the
number of runs that enter meanwhile. GPU memory is what B stands for and the admission does not see the GPU (v3.2
section 2), so this excess is a named state in section 6 and the measurement reports **its duration and the GPU
memory maximum while it lasts** (section 8). No new number: B is reused; the per-run index concurrency is
`B − runs − look-aheads in flight − head canonicals in flight`, whatever it comes to. **Pacing (round 2):** with
the lab's K = 2 the dispatch is paced by the canonical step (~80 s per range, one head plus one look-ahead) against
a ~262 s index step, so a run alone reaches about **three** index children in flight by pacing whatever B allows
(and, in branch A, about where the runtime saturates, section 2); C1's `index_in_flight_max` expectation is 3, not
B − 1.

`adopt` (`:102-108`): a look-ahead call the dispatcher takes becomes the run's own count only while the run holds
no index child; otherwise it keeps its grant until its call returns (the grant is released in `start`'s goroutine
as today, `lookahead.go:282-285`). Simplest statement: the run's single count is "the frontier's call"; a call is
either the frontier's or holds a grant; `adopt` moves the frontier's call out of the list and nothing else changes.
**Promotion on frontier advance:** when the frontier's child completes and the next in-flight index child becomes
the frontier, that child **releases its grant** at once (it is now covered by the run's count), so the run's one
count never sits idle and the in-flight set stays at the structural bound; a dispatch waiting for a grant is woken
by that release as by any other. Mutant: no promotion → with B = 3 and one run, the third child waits although the
run's count is idle (the budget pin counts two in flight with one waiting after the frontier advanced).

### 3.3 Failure: cancel the siblings, compensate each (unit I1)

Production cancels a document's sibling tasks on a hard failure (`task_executor.py:268-279`); the lab does the same
inside one run. On the origin:

- the index pool is cancelled; every in-flight `Index` call sees its `held` context end with the pool's cause (not
  a lost lease); `CallIndex` returns, the gateway is stopped (`sidecar.go:284`, drains in-flight mutations), and
  **Compensate** runs for that attempt (`:341`): its journalled points, its put objects, its checkpoint (disjoint
  from every sibling's, O16; a superseded TOC id excepted, section 3.5). A drain failure skips compensation
  (`:329-333`) and the purge owns it, as today. Concurrent compensations of two cancelled siblings are independent.
- a lost run lease (`errLeaseLost`) reaches every child through `ctx` as today: no compensation, the ledger makes
  the next owner purge (`:334-340`).
- a user stop: as a lost lease path without the lease cause (context error), STOPPED; the sweep purges.
- the run returns the origin's `rangeError`; `runTask` writes FAILED with the text; the sweep purges by doc_id.

Letting in-flight siblings finish instead (v3 D2's choice for the one index that was in flight) would hold up to
`IndexBudget` 3 h per sibling for a run that is already failed; rejected (operator Q4 records the alternative).

### 3.4 Interaction with the admission (v3.2), the leases and the lock order

- Each index child takes `Admit` where it takes shared today (`sidecar.go:212`), after its budget grant and before
  its leases. Range 0's index is cold (alone); from range 1 every index child is a warm `wait` take with the index
  reservation (`est` = the observed index tree peak). Two index children of one document and one look-ahead
  canonical are three reservations against L; the admission admits what fits and queues the rest FIFO. The
  dispatcher's grant is held while a child waits at the admission (a grant is a GPU count, the admission a memory
  count; neither waits on the other's release in a cycle: a reservation holder never waits on a grant). A vision
  `IndexRequest` carries the whole b64 source (`runner.go:733`), so the Go-side payload grows with every in-flight
  index child; v3.2's `parentBytes` (1 × R per index call, section 3.3 there) reserves it per child, and the
  pre-purge R4 check already uses the index path's `1 × (b64 + maxResult)`: nothing new to reserve here.
- Leases: each child holds one vision slot and one tenant slot for its call. With `vision_slots` 1 the second
  sibling waits up to `VisionWait` for the first; an unfair poll (`slot_lock.go`) can starve one sibling into
  `ErrVisionRuntimeBusy` after 3 h, which is the origin (as a cross-run starvation is today). **Cross-run
  starvation, named (r1 F9):** a large run alone (B = 5, three vision slots in the lab) can hold **every** vision
  slot for hours with its index children; an ordinary document's index then polls the unfair lease
  (`slot_lock.go`, `VisionWait = IndexBudget`, `sidecar.go:87, 222-226`) and may fail `ErrVisionRuntimeBusy` after
  3 h, against v3.2's own goal that ordinary documents run beside a large run. Magnitude SUSPECTED (never
  observed: today a run holds one slot). The structural answer is not a per-run slot cap but **arrival order at
  the lease**: a FIFO ticket on the vision lease (waiters take a ticket key, slots are handed to the lowest
  ticket), so a sibling dispatched after an ordinary document's index waits behind it; that is its own unit on the
  slotted lock (not in I1-I7) and operator question Q9. Named for that unit (round 2 F9): a ticket needs a **TTL
  and renewal while its holder waits** (a dead waiter's ticket would otherwise head-of-line block the queue), must
  coexist with the slotted lock's writer-intent key (`IntentKey`, `slot_lock.go`), and is scoped to
  `VisionRuntimeLease` only (`SlotLock` also serves the tenant lock, the look-ahead slots and the large-source
  gate); arrival order bounds the wait, it does not shorten it. Until then the measurement's C2 pass line reads the
  ordinary documents' lease waits and requires zero `ErrVisionRuntimeBusy`.
- No new cycle: an index child waits only on the budget (released by siblings' returns, which wait on nothing of
  this run), the admission (v3.2's argument), the leases (holders release without waiting on this run) and the
  runtime (a request). The dispatcher waits on `take` (a canonical, bounded by `CanonicalBudget`) and on a grant.
  The look-ahead's `fill` never waits. The origin cancels every wait of this run.
- L26 text: "an index call holds a budget grant (the frontier's call: the run's count) before the admission, the
  vision lease and the tenant lock; several index calls of one run may hold them at once; they start in range order
  and complete in any".

### 3.5 Identity across in-flight siblings: the TOC write order (no registry; r1 F2, F3)

For non-overlapping page ranges of a PDF the chunk ids, vision unit ids, object keys and checkpoints of two ranges
are disjoint (O16); overlapping plans run with `ahead == nil`, sequentially (section 3.1). v1's per-run journal
registry is **dropped** (r1 F3): no index retry exists (`runner.go:744`), every compensation ends in the run's
failure and the doc_id purge, so a spared point has no consumer, and two siblings compensating at once would have
had no defined "later". Compensation stays per attempt, concurrent compensations touch disjoint ids.

The one identity two ranges can share is the **TOC row**: equal content gives an equal id (`toc.go:63-68`) with a
**different payload** per range (the row deep-copies its own range's last text row, `task_handler.py:1389-1394`),
and today range order decides which payload survives (the highest range's). Policy (Q5, decided here): **the
sequential outcome is kept — the highest range's TOC row survives — without an in-run wait on other ranges.** The
TOC route is the one admitted write of a range the gateway recognises by id (`checkTOCPoint`/`commitTOC`,
`toc.go:92-`; the forward happens later in `serveQdrant`, round 2 F2). The run keeps `tocWriter`, a mutex-guarded
map `id → the highest ordinal that has forwarded that id`. **Ordering is enforced at the forward, not at the
admission:** a gateway forwarding a TOC upsert of id T takes the run's `tocWriter` mutex **for the whole forward,
through the upstream response** (one TOC row per range: negligible), compares its ordinal with `tocWriter[T]`: lower
→ answered locally (200, not forwarded, journalled as superseded); higher or absent → forwarded, and on the
upstream's 2xx `tocWriter[T]` becomes this ordinal. Two overlapping forwards of T therefore never race at Qdrant;
the last to apply is the highest ordinal, whatever the completion order. **Ownership is read at delete time:**
`Compensate` consults `tocWriter` when it deletes journalled ids and skips an id whose recorded writer is another
ordinal (covering both the superseded attempt and a writer later overtaken by a higher ordinal); the run fails and
purges anyway. Reachability is near zero (O16: the TOC JSON carries the range's chunk ids), so the rule is small
and its pin is the proof, not a measurement. Alternative
recorded for the operator: a turnstile that makes range i's TOC write wait for every lower range's completion
(restores order by waiting; bounded by the lower ranges' index steps; rejected as the default because it reintroduces
an in-run wait for a case that is near-unreachable).

## 4. Order-dependent pieces, made order-free or reordered at the fold

| Piece | Today | After |
|---|---|---|
| metadata fold (O5) | folded as each range completes, in range order | buffered per range; folded at the frontier in range order; `TestFoldEqualsApplyingEachRangeInTurn` unchanged and the new pin folds a 3-range run completing 2, 0, 1 and compares with the sequential fold |
| counts (O10) | summed in order | summed under the mutex; commutative |
| ledger (O9) | `CompleteRange` in order | per range on completion; the ledger's rows are keyed by id; `ledger_rows_eq_ranges` and `ledger_progress` gates read the same |
| Steps (O8) | "canonical a-b" then "index a-b" per range in order | the canonical Step at dispatch (range order), the index Step at completion (any order); `MarkDone` by name is order-free; lifecycle rows change order (Q6) |
| canonical window (O2) | anchored on the index position | anchored on the dispatch position d |
| origin gate (O3) | once per loop iteration | before every dispatch; siblings cancelled |
| `DocEnabled` (O11) | live per call | live per call; the pin keyed by task id |
| budget (O6, O7) | one count per run | one count for the frontier's call, a grant per other in-flight index child |
| compensation (O15) | per attempt | per attempt, unchanged (disjoint ids); the superseded TOC row is not the superseded attempt's to delete (3.5) |
| TOC row with a shared id (O16) | range order decides the surviving payload | the highest ordinal's write wins by the local answer, no wait (3.5) |
| head canonical (O6) | the run's count | a blocking grant when an index child is in flight (3.1, r1 F1) |

## 5. What this design does not change

The slots (`vision_slots`, `index_slots`), B, K, C, the budgets, `largeSource` and the gate, the admission rule, the
settings fence, the gateway's admission of rows and unit ids, the purge, the sweep, the enrichment row, the VG
build, `docState.apply`, the API. The sidecar (Python) is untouched: the per-unit `/pooling` request shape is a
finding for C0 and, in branch B, a separate unit on the vendored path (Q3), never part of this one.

## 6. Failure states, collected

| State | Behaviour | Surfaced as |
|---|---|---|
| an index child fails (sidecar error, gateway refusal, TOC mismatch) | origin recorded; pool cancelled; siblings compensate; run FAILED with the first error's `rangeError` | task FAILED with the text; the run-end line with `index_in_flight_max`, `cancelled_siblings` |
| a sibling's compensation fails (drain timeout, Qdrant error) | that child's error joined to its own result; the run's error stays the origin; the purge sweep owns the rest | `compensate:` in the log; the sweep's purge line |
| lost run lease during parallel index | every child ends with `errLeaseLost`; no compensation; redelivery purges by the ledger | as deployed |
| user stop | pool cancelled; children compensate where the drain succeeds; STOPPED; the sweep purges | as deployed |
| no budget grant (B − runs − look-aheads − head canonicals = 0) | the dispatcher waits for a sibling's return before starting the next index child **or a head canonical** (the run's own count always lets the frontier's call start when nothing of the run is in flight) | run-end line `index_waits_for_grant`, `head_canonical_waits_for_grant` (count, seconds) |
| budget exceeded (entries over B with no look-ahead to cancel) | as today's `victim == nil` case, no refusal, no delay, but lasting the rest of the index steps whose grants are held (up to `IndexBudget`), bounded in size by the runs that enter meanwhile (r1 F7) | run-end line of the budget: `over_budget_seconds`, `over_budget_max`; the measurement reports the GPU memory maximum while it lasts |
| vision lease starvation among siblings | the starved sibling fails with `ErrVisionRuntimeBusy` after `VisionWait` → origin | FAILED, as across runs today |
| **vision lease starvation of another run** (r1 F9) | a large run's index children hold every vision slot; an ordinary document's index polls up to `VisionWait` and may fail `ErrVisionRuntimeBusy` before any write | that document FAILED, retried by re-parse; C2's pass line (zero such failures, lease waits reported); Q9's FIFO ticket is the structural answer |
| admission queues a sibling (warm, does not fit now) | the sibling waits FIFO holding its grant; the other in-flight children run; no cycle; the admission's order among this run's children is arrival at `Admit`, not range order (r1 F8) | v3.2's admission lines |
| cold range 0 | index 0 alone; parallel index from range 1 | v3.2's cold line |
| overlapping plan | one index in flight (today's rule) | the look-ahead's `nil` line |
| shared TOC id across siblings | the highest ordinal's row is the one written; a lower ordinal's upsert is answered locally; neither compensation deletes the other's write | run-end line `toc_superseded` (count) |
| `ahead == nil` (code default K = 1, overlapping plan, no lock or budget) | today's sequential loop, one index at a time | the look-ahead's existing `nil` behaviour |
| an index child killed by the OOM killer | its call fails → origin; v3.2's rollback of the index record | FAILED, `memory.events` |

## 7. Pins (one per cell: input shape × code path) and mutants

Layers: `runner_test.go` / `lookahead_test.go` with a `pipeSidecar`-style fake whose `Index` blocks per range on a
channel the test releases in any order; `budget_test.go` for grants; `sidecar_test.go` / `forkindex` tests for the
TOC write order; the recorded sidecar for counts and the fold.

| Cell | Pin |
|---|---|
| 3 ranges, index released 2, 0, 1 | `CompleteRange` order = completion order; counts = sum; `out.Metadata` = the sequential fold (differing deltas, L21); every index **dispatched** in range order (the fake records the dispatch event, the order of `Index` entry is not asserted, r1 F8) (mutant: fold at completion → the differing-delta pin fails; mutant: dispatch out of range order → the dispatch-order pin fails) |
| `ahead == nil` (K = 1, or an overlapping plan) | today's exact interleaving: canonical 0, index 0, canonical 1, index 1; one index in flight although B and the slots allow two (replaces the overlapping-plan cell; r1 F10) |
| head canonical counted (r1 F1, round 2 N1) | B = 2, one run: range 0's index in flight (the run's count) **and** range 1's look-ahead canonical on the last grant (the named second holder); range 2's canonical was never started ahead; the dispatcher's `take(2)` waits for a grant, so range 2's canonical starts only when range 1's canonical or range 0's index returns (mutant: start the head canonical with no grant → three GPU children on B = 2) |
| head canonical with a free grant | B = 2, one run, only range 0's index in flight: `take(1)` with a dispatcher grant starts range 1's canonical **at once** (runs 1 + grants 1 = 2); the next child waits |
| taken call non-preemptable (round 2 F1) | B = 2, run A: index d−1 in flight (run count), look-ahead d on a grant, `take(d)` adopts it (kept, now non-preemptable); run B enters over B → the budget breaks without a victim, look-ahead d is **not** cancelled, no rerun (mutants: `adopt` keeps the grant preemptable → run B's entry cancels d, `take` reruns it, the fake counts three children on B = 2; `take` reruns a preempted call with a nil grant → the same count) |
| grant wait wakes on the run's own completion (round 2 N2) | B = runs (two runs, B = 2, each with its frontier index in flight on the run count, no grants); run A's dispatcher waits for canonical 1's grant; run A's index 0 completes → f = d → canonical 1 starts on the run count at once (mutant: budget-only wake → the pin times out) |
| head canonical with nothing in flight | f = d: the head canonical starts at once under the run's count, as today |
| source above `largeSource` with a look-ahead (round 2 N3) | a document of `largeSource + 1` bytes with K = 2, C = 1 and the budget: the look-ahead is **not** nil and two index children are in flight (fails until V4 removes `lookahead.go:83`'s test; the pin is the precondition's proof) |
| frontier advance | after 2 and 0 complete, f = 1; after 1, f = 3 and the fold holds all three in order |
| canonical window on d | with two index children in flight (d = 2, f = 0) the look-ahead starts canonical 3 (window from d), not canonical 1 (mutant: window from f → the pin sees no canonical 3 while 0 is in flight) |
| grants (r1 F6: fixtures at B = 2) | B = 2, one run: the frontier's call counts one, the second index child holds a grant, a third dispatch waits until one returns (mutant: drop the index grant → three in flight; mutant: make the grant preemptable → an entering run cancels an index child, the pin sees a compensation) |
| grants with a third holder | B = 3, one run, one look-ahead canonical in flight (its grant): the frontier's index counts one, a second index child holds the last grant, a third dispatch waits (the look-ahead grant is the named third holder) |
| grant promotion (B = 2) | ranges 0 and 1 in flight (0 the frontier, 1 on a grant), range 2 waiting; range 0 completes → range 1 releases its grant on becoming the frontier and range 2 starts at once (mutant: no release on promotion → range 2 still waits with the run's count idle) |
| budget over B with no look-ahead | a second run's `enter` with two index children in flight breaks without cancelling; the budget line reports the excess |
| origin with siblings in flight | an index error of range 1 while 0 and 2 run: 0 and 2 are cancelled, each sees `Stop` then `Compensate` on its gateway, no further dispatch, the run returns range 1's error (mutants: let siblings finish → the pin's cancelled-count is 0; start range 3 after the origin → the no-further-index pin fails) |
| canonical error with index siblings in flight | the look-ahead's origin cancels the index pool too; same shape |
| lost lease with two index children | both return `errLeaseLost`; `Compensate` never called (existing semantics, extended to two) |
| stop | both cancelled; compensation where the fake drain succeeds; `context.Canceled` reaches `Run` as a stop |
| TOC write order (r1 F2) | ranges 0 and 1 in flight, both report TOC id T with **differing payloads** (fake rows: different `q_vec` and positions); range 1 forwards T first; range 0's upsert of T is answered locally and not forwarded; the stored row is range 1's (the sequential outcome); range 0's compensation (if range 0 then fails) deletes nothing under T; the run-end line counts `toc_superseded` 1 (mutants: forward both → the fake backend holds range 0's payload when it completes last; delete T in range 0's compensation → the pin's stored row is gone) |
| TOC overlapping forwards (round 2 F2) | range 0 and range 1 forward T **concurrently** (the fake upstream holds both requests, then answers range 1 first and range 0 last): the `tocWriter` mutex serialises them through the response, range 0's forward is answered locally once range 1's response has set the entry, the stored row is range 1's (mutant: compare at admission and forward outside the mutex → the fake upstream applies range 0 last) |
| TOC ownership at delete time | range 0 forwards T first (entry 0), range 1 overtakes (entry 1), range 0 then fails: its compensation reads `tocWriter[T] = 1` and spares T; range 1 then fails: deletes T (mutant: decide at admission → range 0 deletes range 1's row) |
| vision lease, 1 slot | two index children of one run: one holds, one waits, then holds (at the run level; today's `TestVisionSlotsAdmitConcurrentRanges` stays at the `Index` level with 2 slots) |
| admission interplay (v3.2 fake signal) | range 0's index runs alone (cold); with a signal that fits two index trees, ranges 1 and 2 index together (beside range 3's look-ahead canonical when it fits too); with a signal that fits one, range 2's child queues at the admission holding its grant and starts when range 1's returns |
| `DocEnabled` per range | the fake `Status` keyed by task id returns "1" for range 0 and "0" for range 1 whatever the completion order (replaces `TestRunnerReadsAvailabilityPerRange`) |
| progress | `Total` 2n once; `MarkDone` for every name; lifecycle rows in completion order (asserted as a set, not a sequence) |
| gate pins | `TestRunnerHoldsTheGateAroundALargeSource` and the small-source twin assert the gate's hold, not the interleaving; the interleaving assertions move to a sequential-fixture pin (`concurrent index 1`, i.e. B − runs = 0) that keeps today's exact sequence |
| run-end line | `index_in_flight_max`, `index_waits_for_grant`, `head_canonical_waits_for_grant`, `cancelled_siblings`, `toc_superseded`, `over_budget_seconds`, `over_budget_max` present |

Mutants, each must fail a named pin: fold at completion; dispatch out of order; window from f; drop the index
grant; drop the head canonical's grant; preemptable index grant; no grant release on promotion; let siblings finish
on the origin; dispatch after the origin; forward a superseded TOC upsert; delete a superseded TOC id in
compensation; skip `Stop` before `Compensate` on a cancelled sibling; count a cancelled sibling's compensation as
the run's error (the origin pin reads range 1's text); release the grant before the child returned (the B = 2 pin
counts three); run the dispatcher with `ahead == nil` (the sequential pin sees two index children).

## 8. Measurement (states, controls, claim per number)

Discipline as M and M-B (v3.2 section 8): fresh `OUTDIR`, the watchdog, the preflight, the admission's record dump,
and in addition the runtime's own timestamped access log (`docker logs -t jina-hf-runtime`, read-only) captured for
every run, since the runtime is the resource under test. Throwaway datasets only; no paid model.

**Runtime bound and abort (r1 F5).** Production's Jina runtime is read-only beyond normal lab ingestion. The
lab-wide vision lease bounds the runtime's concurrent lab clients at `vision_slots` (3, live config) in every run
below, C0 included: C0 is ordinary lab ingestion of two or three throwaway documents, nothing more. Every run's
harness tails the runtime's access log and **aborts (stops its documents) the moment a request from any address
other than the lab's forwarder (172.18.0.16) appears**; windows that contain such a request are discarded from
the analysis even when the run goes on. Host CPU (`/proc/stat`, 1 s) is sampled throughout: the client children
and the runtime share the host's cores, so a CPU-saturated window is reported as such and not read as the
runtime's service time.

**Per-child loop phases (r1 F4, round 2 F4).** The runtime's log cannot tell two lab children apart (one forwarder
address, ephemeral ports), and the overlap of two index **steps** is not the overlap of their `/pooling` loops
(each step has ~50 s of start, ~13 s of text embedding and 25-35 s of render outside the loop, section 2). The
vision puts do **not** bracket the loop either (round 2 F4): region units, the bulk, carry an `img_id` and are
never put (`task_executor.py:1667-1674`), so v2's put bracket covered only the page head of the loop. The loop is
bracketed instead by the sidecar's **per-batch progress lines**, `Vision multivector encoding: batch i/n (k/m
units)...` (`task_executor.py:1581-1584`, emitted before every batch's encode when n > 1), which carry the batch
index, the unit count m and the child's task: the first and last such line of an attempt bracket its loop, and
their spacing is the child's per-batch rate. **Verified at C0 setup, not assumed:** that the lab's index mode
surfaces these progress lines with timestamps where the harness can read them (the ingestor's task log or the
sidecar's stderr capture); if it does not, C0 is blocked until it does (nothing else of the child's loop is
observable from the lab side: the puts are after the page head, the upserts are after the loop), and that is a
C0-setup finding, not a reason to use a weaker bracket. Windows are "all clients in-loop" only when every running
child is between its first and last batch line.

| Run | State / control | Does | Claim each number proves | Fails when |
|---|---|---|---|---|
| **C0 runtime service time (before any code; r1 F4)** | **control: a same-session solo pass of the same documents** (each parsed alone, its per-child loop gap g₁ from its own put timestamps and the runtime's gap in its loop window; the live run's 0.57-0.61 s is a cross-check only, different document, different session) | the same two throwaway vision documents parsed at once (two workers; `vision_slots` 3 unchanged; no code change); the runtime's **merged** gap is read only in windows where **both** children are in-loop (per-child puts, above); per-child loop gaps g₂ from the puts; host CPU and GPU utilisation sampled | **the branch**: merged gap ≈ g₁/2 and g₂ ≈ g₁ → branch A, f_rt ≤ 0.5; merged gap ≈ g₁ and g₂ ≈ 2·g₁ → branch B, f_rt ≈ 1; in between f_rt = merged/g₁. **Resolving f_rt below 0.5** (which C1's p_eff = min(children, 1/f_rt) needs): a third document at once (three workers; still within `vision_slots` 3): the merged gap with three in-loop clients is g₁/3 only while the runtime has room, else it is f_rt·g₁; the knee between two and three clients is f_rt | no both-in-loop window of ≥ 60 s (schedule again); host CPU saturated in the window (report, re-run); a foreign client in the window (abort, discard); GPU memory above the watchdog line. **Scheduling:** under the deployed exclusive binary every child waits while a large run is in flight (`99569ec4` now, then `c804462f`, `a6b6a296`), so C0 runs only between large runs or after the queue |
| C0' request shape | the code (`huggingface_retrieval_runtime.py:250-262`: one request per image) | count `/pooling` requests per index step against the unit count m of the step's batch lines (`k/m units`) | the code's one-request-per-image reproduced on the wire (the lever in branch B is then the client's loop) | — |
| C1 index pool, alone | controls: r1 serial 34,736 s; v3.2's R-A prediction 26,991 s (overlap only) | `69f1d25c` (or `a6b6a296`, Q6 of v3.2) under v3.2 + this design, alone | wall ≤ the branch's floor + 10 %, where the floor is c₀ + i₀ (cold, serial) + Σ_{n≥1} index_n / p_eff with p_eff = min(the in-flight index children observed from range 1 on, 1/f_rt) and f_rt from C0 (branch A: p_eff is the children; branch B: p_eff ≈ 1 and only the in-child ~35 % of each step is hidden); the report gives the observed `index_in_flight_max` (expected about 3 by K = 2's canonical pacing, section 3.2, not B − 1), the runtime's merged request rate, and the wall against both floors; counts equal to r1's (29,712 / 697,807); `oom_kill 0`; `actual/est ≤ 1` for every warm index admission; no `ErrVisionRuntimeBusy`; steady-state composite peak reported as the number of index trees in flight × their tree size (the admission's decision, not a target) | `oom_kill > 0`, a refusal, counts differ, a sibling starved |
| C2 index pool beside load | control: v3.2's R-C | R-B's load at depth 4 with the large run | the same, with the runtime's merged request rate as the shared-resource number: ordinary documents' per-range time against M's control; **the ordinary documents' vision-lease waits (max, total) and zero `ErrVisionRuntimeBusy`** (r1 F9: the large run's children may hold every slot); the over-B excess: `over_budget_seconds`, `over_budget_max`, and the GPU memory maximum while it lasts (r1 F7) | as C1; an `ErrVisionRuntimeBusy` of an ordinary document is a fail of this cell and the evidence for Q9 |
| C3 cleanup | — | `cleanup.sh`: 0 everywhere | — | leftovers |

Pass: C0 reported with its branch **before** I1 starts; C1's wall under its branch's floor + 10 % with the counts
equal and no kill, refusal or starvation. A C0 result in branch B ends this design at section 2's lever (Q3) with
the runner change deferred: the honest outcome, not a failure of the measurement.

## 9. Units (one job, input, output, failure state) and size

| Unit | Job | Input | Output | Failure state | Size |
|---|---|---|---|---|---|
| I0 | this enumeration (section 1) and C0 (section 8), reviewed before any code | the code, the runtime log | sections 1, 2, 8 | a writer missed → added before I1; C0 in branch B → stop after I0 | this document; C0 one day of lab time, no code |
| I1 | the dispatcher: d/f, the index pool, completion, the frontier fold, the origin with sibling cancel, the head canonical's grant handed to `take` and the non-preemptable adopt (F1), the grant wait's wake on the run's own completions (N2), `ahead == nil` untouched (F10) | `Runner.run`, `lookahead` (`next := d`, `take(d, grant)`); **precondition: v3.2 V4 merged (`1f748e0f5` on `lab/u2-admission`: `lookahead.go:83` without the large-source test; N3)** | the loop replaced; run-end line | the pins of section 7; a sibling that cannot be cancelled within `StopTimeout` → the drain-failure path (purge) | 3-4 days |
| I2 | index grants in `ChildBudget` (`tryIndex` blocking variant for the dispatcher, non-preemptable), promotion release, `adopt` restated | `budget.go` | grants | the over-B excess named, counted and timed (F7) | 1 day |
| I3 | **dropped** (r1 F3). In its place, small: the TOC write-order rule of 3.5 (`tocWriter` on the run, the local answer in the gateway's TOC route, the compensation exclusion) | `ProcessSidecar.Index`, `forkindex` TOC route and `Compensate` | the pins of 3.5 | a `tocWriter` lookup error → forward as today (the sequential last-writer-wins is then the completion order; logged) | half a day |
| I4 | pins and mutants (section 7), the broken pins replaced | I1-I3 | green, every mutant killed | — | 2 days |
| I5 | L26 text, the rebase prompt, the invariant verification entry | I1-I3 | docs | — | half a day |
| I6 | review: sol on everything; **one astra pass on I1 + I2 only** with one question: "can the dispatcher, the sibling cancel with per-attempt compensation, the non-preemptable grants (index children, the head canonical handed to `take`, the adopted look-ahead), the grant wait's wake condition (grant available or f = d, re-checked on the run's own completions), the grant promotion on frontier advance and the TOC forward serialised through the upstream response deadlock, stall B runs with their frontiers complete, leave the run's count idle, forward or delete a superseded TOC write, or dispatch after the origin under any completion, arrival or cancel order?" | I1-I5 | SHIP | two rounds max; round two records the remaining risk | 1-2 days |
| I7 | C1-C3 | deploy | verdict | per run (section 8) | C1 ~3-8 h of wall + analysis; C2 ~8 h |

About two weeks of calendar after v3.2's V4 is merged (I1 edits the same `Runner.run` and `lookahead` that V4
edits: the same worktree, after it, never in parallel with it); C0 can run **now** (no code) and should, because it
decides whether I1 is worth building.

## 10. Operator questions

- Q1 Sequence: C0 as soon as the lab is between large runs (one lab day, two throwaway vision documents, read-only
  on the runtime; under the exclusive binary nothing overlaps a large run, so C0 waits for `99569ec4` and the queue
  or is slotted between them), I1-I7 after v3.2's V4 lands in `lab/u2-admission`? (Recommended.) Or defer the
  whole design until M-B reports?
- Q2 C0's pass line: is f_rt ≤ 0.5 (the runtime's share of the 0.58 s at most half) the threshold for building I1?
  Below it the gain is bounded by B, the slots and the admission; above it the gain is the in-child 35 % only.
- Q3 Branch B levers are production-owned: the runtime's `HF_RUNTIME_MAX_BATCH_SIZE` (1, memory discipline), a
  second uvicorn worker or a lab-owned runtime instance on the same GPU (16.5 GiB of it in use now), or the vendored
  client posting several units per `/pooling` request (lab sidecar code). Which may be raised, and where?
- Q4 On the origin, cancel the in-flight siblings and compensate each (production's rule; recommended), or let
  them finish (up to 3 h each for a failed run)?
- Q5 The shared TOC id (3.5): keep the sequential outcome by the highest-ordinal-wins local answer with no wait
  (recommended; a near-unreachable case, one small rule, pinned), or the turnstile that makes a range's TOC write
  wait for every lower range (restores order by waiting), or accept completion-order nondeterminism and record it?
- Q9 Cross-run vision-lease starvation (3.4, r1 F9): a FIFO ticket on the vision lease as its own unit on the
  slotted lock (recommended; structural, no per-run cap), or accept the risk with C2's pass line as the detector?
- Q6 Lifecycle rows of a run change from range order to completion order (the progress percent and the Steps set
  do not). Acceptable, or must the index Steps be emitted at the frontier (delayed, in order)?
- Q7 B = 5 is shared by runs, look-ahead canonicals and now index children; with five runs in flight no second
  index child fits. B is the GPU-memory sizing (0.6-1.65 GiB per child): re-derive it from the GPU's free memory, or
  leave it and accept that index parallelism is an alone-run gain?
- Q8 `vision_slots` / `index_slots` (3, verified live config): keep? With 1 the design is inert for vision
  ranges; with 3 a large run alone can take all three (Q9).

## Impact checked

- `codegraph callers`: `Runner.indexRange`, `CompleteRange` (4 definitions), `foldMetadata`, `ProcessSidecar.Index`
  (29), `Runner.Run` (forkrun: `runForkDocument` + tests), `holdTenant`, `lookahead.take`, `lookahead.admit`,
  `PurgeDocument` (14 definitions), `Gateway.Compensate`, `TaskCheckpoint`. `codegraph impact Runner.run` (44).
- Serena `find_referencing_symbols`: `Progress` (`Run`, `run`, `lookahead_test.go:716`), `IndexAttempt` (every
  entry, fake and test listed in section 1).
- Citations corrected in v2 (r1 Q4): `TOCChunkID` is xxh64 (`toc.go:63-68`); `fork_sidecar_config.go:357`;
  `checkSettingsGeneration :415`; `lookahead_test.go:706-757`; `chunk_identity.py:33-38`; the TOC row is built in
  `task_executor_refactor/task_handler.py:1337-1399` (`_build_toc`), not `task_executor.py:2295`; production
  `server.py` `/pooling` image encode `:420`, response `:423`, batch encode `:333-352`; the per-image request loop
  `huggingface_retrieval_runtime.py:250-262`.
- Read: `runner.go:95-145, 230-789`, `lookahead.go`, `sidecar.go`, `budget.go`, `metadata.go`, `slot_lock.go:1-60`,
  `state.go:110-332`, `progress_sink.go:150-200`, `fork_document.go:54-300` (+ the sweep's outline), `runner_test.go:
  340-539`, the vendored `task_executor.py` (`embedding` 2355-2460, `_render_vision_units` 1025-1075,
  `_encode_vision_units` 1531-1545, `_vision_batch_size` 564-571, `build_TOC` 2295), `embedding_model.py` (645-702,
  1049, 1385), `chunk_identity.py`, `toc.go`, `canonical_index.py` (340-432); production (read-only):
  `jina_runtime/server.py` (51-60, 111-128, 180-190, 255-300, 312-332, 373-392), `task_executor.py:268-301,
  2108-2135`, `task_executor_limiter.py`; the lab egress `tools/golabegress/main.go`; v3.2, its r2/r3 reviews, the P5 range-parallel enumeration and design, the
  index-concurrency design; the r1 evidence folder (read-only).
- Lab probes (read-only, under `timeout`): `docker ps`, the ingestor's `/proc` for live children, `docker inspect` of
  the runtime and the egress, `/health`, `docker logs -t` of the runtime (24 h) and the ingestor (60 min), `docker
  stats --no-stream`, host `nvidia-smi` (60 s). One invalid probe is **not** cited: a `curl` to `/pooling` without
  the runtime's key returned a 91-byte refusal in 1 ms (no timing was obtained).
- Blast radius for an implementer's brief: `runner.go:395-455` (the loop), `lookahead.go:54, 110-147, 238-248`
  (`next` → d), `budget.go` (`tryIndex`, promotion, `adopt`), `sidecar.go:204-345` (the `tocWriter` collaborator),
  `forkindex/toc.go` (the TOC route's local answer) and `state.go:252-286` (`Compensate` exclusion), the tests of
  section 1.2, the L26 text; nothing in the sidecar.

## Hard facts of the brief, checked

| Brief | Verdict |
|---|---|
| runner keeps the index in range order, `runner.go:395-398` | VERIFIED |
| look-ahead `started[j]` at `:259`; take/fill `:113-145` | `started[j]` `:259` VERIFIED; `take` is `:110-147`, `fill` `:164-234` (offset only) |
| `ProcessSidecar.Index` `:212` shared, `:223` vision lease, `:253`/`:360` tenant lock | VERIFIED |
| `VisionSlots` lab 3, code default 1 | VERIFIED: code default 1 (`fork_sidecar_config.go:357`); lab 3 in the live config `/home/jo/rf/config_go/service_conf.go-lab.yaml:77` (with `index_slots 3`, `canonical_parallel 2`, `canonical_lookahead_slots 1`, `canonical_lookahead_children 5`, `:76-82`; r1 F12) |
| index Σ 26,715 s, avg 261.9, child HWM ~3.4 GiB, canonical Σ 8,021 s | VERIFIED from `steps.tsv` / `result.json` |
| composite 6.38 GiB during index; floor ~26,990 s; prod 7,991 s | not recomputed here (v3.2's numbers; 26,991 s reproduced by r3 round 2) |
| "GPU encoder single process" as a candidate bottleneck | the runtime **is** single-process and synchronous (VERIFIED), but its GPU is ~6 % busy during the loop (VERIFIED); whether its CPU-side service time or the client's turnaround is the 0.58 s is UNMEASURED (C0) |

## Review findings (r1, sol on v1 `ee210af26`), disposition in v2

| F | Verdict in v2 | Where |
|---|---|---|
| F1 head canonical uncounted | FIXED | 3.1: a head canonical started while an index child is in flight takes a blocking, non-preemptable grant from the dispatcher (never from `take`); with f = d the run's count covers it; 4 row; 6 row; two pins and a mutant in 7; I1 |
| F2 TOC shared id, differing payloads | FIXED | 0 (the deep copy, xxh64), O16 (payload, reachability), 3.5 (highest ordinal wins by a local answer, no wait; the turnstile recorded as the alternative), 4 row, 6 row, two pins with differing payloads and two mutants, Q5 |
| F3 registry without a consumer, race | FIXED (dropped) | 3.5, O15 (`runner.go:744`: every compensation ends in failure + purge), 9 (I3 replaced by the half-day TOC rule), blast radius |
| F4 C0 cannot decide the branch | FIXED | 8: per-child loop phases from the attempt's vision puts (lab side), same-session solo control of the same documents, merged gap only while all clients are in-loop, host CPU sampled, a third client resolves f_rt below 0.5; C0' against the code's one request per image |
| F5 runtime bound and abort | FIXED | 8: clients bounded by `vision_slots` 3 (normal lab ingestion), abort on a foreign client, foreign windows discarded, for C0/C1/C2 |
| F6 grant pins at B = 3 | FIXED | 7: fixtures at B = 2; a B = 3 cell names the third holder (a look-ahead grant); promotion pin at B = 2 |
| F7 over-B "transient" | FIXED | 3.2 and 6: the excess lasts the rest of the held index steps (55-412 s, ≤ `IndexBudget`), bounded by the runs that enter; the measurement reports `over_budget_seconds`, `over_budget_max` and the GPU memory maximum while it lasts (C2) |
| F8 range order beyond dispatch | FIXED | 3.1 ("range order is the dispatch order only"), 6 rows, the pin asserts the dispatch event |
| F9 cross-run lease starvation | NAMED | 3.4 (a large run can hold every vision slot; `ErrVisionRuntimeBusy` for an ordinary document after `VisionWait`), 6 row, C2 pass line, Q9 (FIFO ticket on the lease as its own unit; no per-run cap) |
| F10 `ahead == nil` | FIXED | 3.1: today's sequential loop unchanged (code default K = 1, overlapping plans); pin and mutant in 7 |
| F11 branch-A bound | FIXED | 2: 30,936 units, 0.26 s |
| F12 lab values | FIXED | 0: verified live config `:76-82`; the brief table; Q8 |
| Q4 citations | FIXED | Impact checked: the list of corrected lines |
| pre-existing TOC double count in `out.ChunkCount` | RECORDED | 1.2: `runner.go:445-449`, a lab bug row, not this design's |

## Review findings (round 2, sol on v2 `290f471d6`), disposition in v2.1

| F | Verdict in v2.1 | Where |
|---|---|---|
| F1 preempted rerun uncounted; `take` decides under `a.mu` | FIXED | 3.1: `adopt` makes a kept grant non-preemptable; a call `take` starts or reruns itself takes only a grant the dispatcher handed to `take(d, grant)`; pin "taken call non-preemptable" with two mutants; I1; I6 question |
| F2 ordering at admission, race at forward; ownership at compensation | FIXED | 3.5: forwards of one TOC id serialised under the run's `tocWriter` mutex through the upstream response; the entry set on the upstream's 2xx; `Compensate` reads `tocWriter` at delete time; pins "overlapping forwards" and "ownership at delete time" |
| F4 put bracket does not span the loop | FIXED | 8: the loop bracketed by the per-batch progress lines (`task_executor.py:1581-1584`), verified at C0 setup to reach the lab with timestamps, else C0 blocked; C0' against the batch lines' unit count |
| N1 pin fixture admits the grant | FIXED | 7: the second holder named (a look-ahead on the last grant); a "free grant → starts at once" cell |
| N2 grant wait never woken by the run's own completion | FIXED | 3.1: wait = grant available or f = d, re-evaluated on the run's own completions; pin with B = runs and a mutant; I1; I6 question |
| N3 `lookahead.go:83` large-source test | FIXED | 3.1 and I1: V4's removal (`1f748e0f5`, `lab/u2-admission`, unmerged) is a precondition; pin with a source above `largeSource` |
| K = 2 pacing | FIXED | 3.2 and C1: about three index children by pacing; `index_in_flight_max` expected 3 |
| F9 ticket | NAMED | 3.4: TTL + renewal while waiting, coexistence with the intent key, scoped to `VisionRuntimeLease`; Q9 |
| `task_handler.py` cite | FIXED | 0: `:1389-1394` |

## Binding on the C0 setup and the code review (operator 2026-11-12: round cap reached, "fold, no third round")

C0 setup (before I1 is decided):
1. The `/pooling` loop is bracketed per child by the batch progress lines (`task_executor.py:1581-1584`) with
   timestamps readable by the harness; verified before the first C0 document; if absent, C0 is blocked (F4).
2. C0 is normal lab ingestion (clients ≤ `vision_slots` 3), same-session solo control of the same documents, merged
   gap only while all clients are in-loop, host CPU sampled, abort and discard on a foreign runtime client (F4, F5).
3. C0' compares the `/pooling` count with the batch lines' unit count.

Code review of I1-I3 (sol; one astra pass on I1 + I2 with the question of I6), each with its pin:
4. No GPU child of a run is uncounted and no taken call is preemptable: `adopt` converts the kept grant; `take`
   starts or reruns only with the dispatcher's grant (F1, N1's fixtures).
5. The grant wait is "grant available or f = d", re-evaluated on the run's own completions (N2).
6. I1 is built on V4's tree: `lookahead.go:83` carries no `doc.Size > largeSource` test; the large-source pin (N3).
7. TOC forwards of one id are serialised under `tocWriter` through the upstream response; ownership is read at
   delete time in `Compensate` (F2).
8. The over-B excess and the ordinary documents' lease waits are reported by the measurement (F7, F9); the budget
   formula and C1 expectation carry the K = 2 pacing.
