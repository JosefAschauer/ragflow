# Design: several index steps of one large document in flight (P5 U2, operator Q7, 2026-11-12, v1)

Operator Q7 of the adaptive admission design (`p5_u2_fewer_workers_design.md` v3.2, "design it now", 2026-11-12).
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
| Vision units are rendered by a single-use grandchild (`task_executor.py:1025-1060`) and encoded in batches of `vision_batch_size` (default 8, `:564-571`) by `_encode_vision_units` (`:1531-1545`); the request stream shows ~one `/pooling` request per unit, so the client posts per unit inside a batch (SUSPECTED: the posting loop was not read) | the files, the request counts |
| The runner indexes in range order: `runner.go:395-398` (comment), the loop `:409-454`; `lookahead.next` is the index position (`lookahead.go:116`), the window `next+1 … next+parallel-1` (`:242`); `started[j]` set in `start` (`:259`); `take` `:110-147`, `fill` `:164-234` | the files (the brief's "take/fill :113-145" is an offset only) |
| `ProcessSidecar.Index`: shared exclusion `sidecar.go:212`, vision lease `:222-231` (`Shared(ctx, max(VisionSlots,1))`), tenant lock `:253` → `holdTenant :360-378`, gateway `:264-279`, `CallIndex :281`, stop + compensation `:282-344` | the file |
| `ChildBudget`: a run counts one from `enter` (`budget.go:44-73`, `runner.go:399`), a look-ahead call one more (`tryAhead :86-97`); an entry over B cancels the newest uncancelled look-ahead (`:51-64`) and breaks when none is left | the file |
| Lab `EmbeddingBatchSize` 16, `DocBulkSize` 4 (`fork_document.go:126-127`); B = `CanonicalLookaheadChildren` (`:141`); `IndexSlots`/`VisionSlots` from `fork_sidecar` (`:111`), code default 1 (`fork_sidecar_config.go:356`) | the files |
| Production: `MAX_CONCURRENT_TASKS` default 5 per executor (`task_executor_limiter.py:20`); a hard failure cancels the document's sibling tasks (`task_executor.py:268-279`, `cancel_all_task_of`); metadata is merged per task under a document lock in finish order (`:2124-2131`); document progress is the mean over rows (enumeration §6) | read-only |

Not verified by this session: the lab's `vision_slots`/`index_slots` values (the brief says 3; the repo template
`docker/config_go/service_conf.go-lab.yaml.tmpl` does not carry them and the live config path was not found by a
read-only probe); the 6.38 GiB composite during index steps and production's 7,991 s wall (cited from v3.2).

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
| O12 | the settings fence | `sidecar.go:237, 260`; `checkSettingsGeneration :414-426` | per index call under the tenant lock; order-free | unchanged |
| O13 | the vision lease and tenant lock | `sidecar.go:222-231, 253, 360-378` | one slot each per index call for the call's life; today a run holds at most one of each | each in-flight index child holds one of each; with 1 slot the siblings serialise at the lease (no gain, no cycle: a holder never waits on its run) |
| O14 | the gateway per attempt | `sidecar.go:264-279`; `forkindex` `New` | one loopback gateway per index call, keyed by the attempt (task id); admits only the attempt's rows, objects and unit ids | unchanged; several gateways of one document live at once (one listener each) |
| O15 | compensation | `sidecar.go:329-344`; `state.go:252-286, 308-331` | deletes **this attempt's journalled ids** in the text and vision collections, removes its put objects, restores its checkpoint; skipped on a lost lease (the purge owns it) | unchanged per attempt; plus the sibling rule of section 4 (I3) for ids shared across in-flight siblings |
| O16 | identities across ranges | chunk id = xxh64(text + doc_id + positions + ordinal) (`chunk_identity.py:18-36`); vision page-unit id doc + page; TOC id sha256(content + doc_id) (`toc.go:63-67`); object keys follow chunk ids (enumeration r1) | for non-overlapping PDF ranges the sets are disjoint except: a TOC chunk whose content equals a sibling's (TOC is built per range from the range's chunks, `task_executor.py:2295`), and text-born formats without positions (one sentinel range: never parallel) | the registry of I3 makes the collision a named, bounded case |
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
the recorded manual pins (`record_manual_test.go`). Each is listed with its replacement in section 7.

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
  SUSPECTED equal) bounds the runtime's service time from above at roughly 0.3 s per unit (25,395 units in 7,991 s
  would be 0.31 s each if the runtime were the only cost), so **the lab's gain from parallel index children would
  saturate at about two to three children**, which is also where B, the slots and the admission's memory put it.
- **Branch B (runtime-bound):** the runtime's own time is ~0.58 s (the Qwen2.5-VL image processor on the CPU, the
  `torch.cuda.empty_cache()` after every single-item batch, the JSON encoding of the multivector, all inside the
  synchronous handler). Then parallel index children gain only the in-child 35 % (about 1.5 ×) and the lever is the
  **request**, not the runner: several units per `/pooling` request (the client posts per unit although it batches
  8, SUSPECTED), a runtime batch size above 1, or a second runtime worker or instance. Those last two are production
  settings (`HF_RUNTIME_MAX_BATCH_SIZE=1` is a memory-discipline choice, `server.py:51-60`): outside the lab's
  authority, operator question Q3.

C0 (section 8) decides the branch before any code: two documents' index steps on the runtime at once, read off the
runtime's own timestamped log. Nothing in this design is built until C0's number exists.

## 3. Mechanism

### 3.1 The dispatcher (unit I1)

`Runner.run` keeps everything before the loop (`:301-408`) and replaces the loop with:

- **Dispatch position d** (next range to start indexing) and **frontier f** (lowest range not yet complete), both
  under one mutex with the per-range state `{canonical taken, index started, index done, result, metadata, err}`.
- **Dispatch loop** (the run's goroutine, in range order): for d = 0 … n-1: `chunks, metadata := ahead.take(d)`
  (unchanged: blocks on the canonical, the window moves with d); emit the canonical Step; `ahead.admit()` (origin
  gate); **acquire an index grant** (section 3.2); start `indexRange(d)` in a goroutine under the **index pool**
  context (a child of the run context, cancelled on the origin); d++. Acquiring a grant blocks only on the budget
  (a sibling's completion wakes it); the leases and the admission are taken inside the child's `Index` as today,
  after the grant, so the lock order stays run lease → gate → budget grant → admission → vision lease → tenant lock
  (L26 as amended by v3.2 section 3.6, where the budget grant is already the look-ahead's place before the child
  admission).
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
budget is exceeded transiently, exactly as today when every look-ahead is already cancelled-but-unreaped
(`victim == nil → break`): the excess is bounded by the number of runs. GPU memory is what B stands for; the
admission does not see the GPU (v3.2 section 2), so this transient excess is named in section 6 and counted by the
measurement. No new number: B is reused; the per-run index concurrency is `B − runs − look-aheads in flight`,
whatever it comes to.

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
  **Compensate** runs for that attempt (`:341`): its journalled points, its put objects, its checkpoint, subject to
  the sibling rule of section 4 (I3). A drain failure skips compensation (`:329-333`) and the purge owns it, as
  today.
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
  `ErrVisionRuntimeBusy` after 3 h, which is the origin (as a cross-run starvation is today). Counted by the
  measurement; the design adds no fairness.
- No new cycle: an index child waits only on the budget (released by siblings' returns, which wait on nothing of
  this run), the admission (v3.2's argument), the leases (holders release without waiting on this run) and the
  runtime (a request). The dispatcher waits on `take` (a canonical, bounded by `CanonicalBudget`) and on a grant.
  The look-ahead's `fill` never waits. The origin cancels every wait of this run.
- L26 text: "an index call holds a budget grant (the frontier's call: the run's count) before the admission, the
  vision lease and the tenant lock; several index calls of one run may hold them at once; they start in range order
  and complete in any".

### 3.5 Identity across in-flight siblings (unit I3)

For non-overlapping page ranges of a PDF the chunk ids, vision unit ids, object keys and checkpoints of two ranges
are disjoint (O16); the only shared identity is a **TOC chunk with identical content** in two ranges (SUSPECTED
rare: the TOC is built from the range's own chunks). Overlapping plans already run sequentially (`overlapping`,
`lookahead.go:94-103`); the dispatcher keeps that rule: an overlapping plan dispatches with at most one index in
flight. For the rest, one structural rule instead of a hope: a **per-run registry** of journalled ids (the
gateways of one run share it; `forkindex.New` gets it as a collaborator): `Compensate` of a failed or cancelled
attempt deletes only the ids **no sibling attempt of the same run journalled**. A point two siblings wrote is
identical (same id, same content) and survives the failing sibling; if both fail, the later compensation deletes it
(it is then nobody else's); the run's failure purges everything anyway. Mutant: delete every journalled id → the
pin's surviving sibling loses its point.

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
| compensation (O15) | per attempt | per attempt minus sibling-journalled ids (I3) |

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
| no budget grant (B − runs − look-aheads = 0) | the dispatcher waits for a sibling's return (the run's own count always lets the frontier's call start) | run-end line `index_waits_for_grant` (count, seconds) |
| budget exceeded transiently (entries over B with no look-ahead to cancel) | as today's `victim == nil` case: no refusal, no delay; bounded by the number of runs | run-end line of the budget (`over_budget_seconds`) |
| vision lease starvation among siblings | the starved sibling fails with `ErrVisionRuntimeBusy` after `VisionWait` → origin | FAILED, as across runs today |
| admission queues a sibling (warm, does not fit now) | the sibling waits FIFO holding its grant; the frontier's call proceeds; no cycle | v3.2's admission lines |
| cold range 0 | index 0 alone; parallel index from range 1 | v3.2's cold line |
| overlapping plan | one index in flight (today's rule) | the look-ahead's `nil` line |
| shared id across siblings (TOC) | compensation spares it; both siblings' upserts are identical | the registry's count in the run-end line |
| an index child killed by the OOM killer | its call fails → origin; v3.2's rollback of the index record | FAILED, `memory.events` |

## 7. Pins (one per cell: input shape × code path) and mutants

Layers: `runner_test.go` / `lookahead_test.go` with a `pipeSidecar`-style fake whose `Index` blocks per range on a
channel the test releases in any order; `budget_test.go` for grants; `sidecar_test.go` / `forkindex` tests for the
registry; the recorded sidecar for counts and the fold.

| Cell | Pin |
|---|---|
| 3 ranges, index released 2, 0, 1 | `CompleteRange` order = completion order; counts = sum; `out.Metadata` = the sequential fold (differing deltas, L21); every index started in range order (mutant: fold at completion → the differing-delta pin fails; mutant: start out of range order → the start-order pin fails) |
| frontier advance | after 2 and 0 complete, f = 1; after 1, f = 3 and the fold holds all three in order |
| canonical window on d | with two index children in flight (d = 2, f = 0) the look-ahead starts canonical 3 (window from d), not canonical 1 (mutant: window from f → the pin sees no canonical 3 while 0 is in flight) |
| grants | B = 3, one run: the frontier's call counts one, the second index child holds a grant, a third dispatch waits until one returns (mutant: drop the index grant → three in flight; mutant: make the grant preemptable → an entering run cancels an index child, the pin sees a compensation) |
| grant promotion | B = 3, ranges 0 and 1 in flight (0 the frontier), range 2 waiting; range 0 completes → range 1 releases its grant on becoming the frontier and range 2 starts at once (mutant: no release on promotion → range 2 still waits with the run's count idle) |
| budget over B with no look-ahead | a second run's `enter` with two index children in flight breaks without cancelling; the budget line reports the excess |
| origin with siblings in flight | an index error of range 1 while 0 and 2 run: 0 and 2 are cancelled, each sees `Stop` then `Compensate` on its gateway, no further dispatch, the run returns range 1's error (mutants: let siblings finish → the pin's cancelled-count is 0; start range 3 after the origin → the no-further-index pin fails) |
| canonical error with index siblings in flight | the look-ahead's origin cancels the index pool too; same shape |
| lost lease with two index children | both return `errLeaseLost`; `Compensate` never called (existing semantics, extended to two) |
| stop | both cancelled; compensation where the fake drain succeeds; `context.Canceled` reaches `Run` as a stop |
| registry (I3) | sibling A journals ids {x, y}, sibling B journals {y}; A fails: A's compensation deletes x only (mutant: delete journalled regardless → y gone); then B fails: B deletes y |
| overlapping plan | one index in flight although B and the slots allow two |
| vision lease, 1 slot | two index children of one run: one holds, one waits, then holds (at the run level; today's `TestVisionSlotsAdmitConcurrentRanges` stays at the `Index` level with 2 slots) |
| admission interplay (v3.2 fake signal) | range 0's index runs alone (cold); with a signal that fits two index trees, ranges 1 and 2 index together (beside range 3's look-ahead canonical when it fits too); with a signal that fits one, range 2's child queues at the admission holding its grant and starts when range 1's returns |
| `DocEnabled` per range | the fake `Status` keyed by task id returns "1" for range 0 and "0" for range 1 whatever the completion order (replaces `TestRunnerReadsAvailabilityPerRange`) |
| progress | `Total` 2n once; `MarkDone` for every name; lifecycle rows in completion order (asserted as a set, not a sequence) |
| gate pins | `TestRunnerHoldsTheGateAroundALargeSource` and the small-source twin assert the gate's hold, not the interleaving; the interleaving assertions move to a sequential-fixture pin (`concurrent index 1`, i.e. B − runs = 0) that keeps today's exact sequence |
| run-end line | `index_in_flight_max`, `index_waits_for_grant`, `cancelled_siblings`, `registry_shared_ids` present |

Mutants, each must fail a named pin: fold at completion; start out of order; window from f; drop the index grant;
preemptable index grant; let siblings finish on the origin; dispatch after the origin; delete every journalled id;
skip `Stop` before `Compensate` on a cancelled sibling; count a cancelled sibling's compensation as the run's error
(the origin pin reads range 1's text); release the grant before the child returned (the budget pin counts three).

## 8. Measurement (states, controls, claim per number)

Discipline as M and M-B (v3.2 section 8): fresh `OUTDIR`, the watchdog, the preflight, the admission's record dump,
and in addition the runtime's own timestamped access log (`docker logs -t jina-hf-runtime`, read-only) captured for
every run, since the runtime is the resource under test. Throwaway datasets only; no paid model.

| Run | State / control | Does | Claim each number proves | Fails when |
|---|---|---|---|---|
| **C0 runtime service time (before any code)** | control: the single-client stream of the live run (median gap 0.57-0.61 s per `/pooling`, GPU ~6 %) | two ordinary vision documents parsed at once in the lab (two workers, `vision_slots` ≥ 2, no code change); the overlap of their index steps is established from the **ingestor's** step lines (the runtime's log cannot tell two lab children apart: both arrive from the forwarder's address with ephemeral ports), and the runtime's **merged** request gap is read inside that window | **the branch**: merged gap ≈ 0.3 s (half the single-client gap) → branch A (the runtime had room); merged gap ≈ 0.6 s (unchanged) → branch B (the runtime is the serial 0.6 s); in between, f_rt = merged gap / single-client gap is the runtime's share. Per-child rates come from the ingestor side (units per step over the step's duration), never from the runtime log | no overlap window (schedule again); GPU memory above the watchdog line. **Scheduling:** under the deployed exclusive binary every child waits while a large run is in flight (`99569ec4` now, then `c804462f`, `a6b6a296`), so C0 runs only between large runs or after the queue |
| C0' request shape | — | count `/pooling` requests per index step against the step's units (text points + 12 pages + region units from the sidecar's own log) | one request per unit (or not), which is the lever in branch B | — |
| C1 index pool, alone | controls: r1 serial 34,736 s; v3.2's R-A prediction 26,991 s (overlap only) | `69f1d25c` (or `a6b6a296`, Q6 of v3.2) under v3.2 + this design, alone | wall ≤ the branch's floor + 10 %, where the floor is c₀ + i₀ (cold, serial) + Σ_{n≥1} index_n / p_eff with p_eff = min(the in-flight index children observed from range 1 on, 1/f_rt) and f_rt from C0 (branch A: p_eff is the children; branch B: p_eff ≈ 1 and only the in-child ~35 % of each step is hidden); the report gives the observed `index_in_flight_max`, the runtime's merged request rate, and the wall against both floors; counts equal to r1's (29,712 / 697,807); `oom_kill 0`; `actual/est ≤ 1` for every warm index admission; no `ErrVisionRuntimeBusy`; steady-state composite peak reported as the number of index trees in flight × their tree size (the admission's decision, not a target) | `oom_kill > 0`, a refusal, counts differ, a sibling starved |
| C2 index pool beside load | control: v3.2's R-C | R-B's load at depth 4 with the large run | the same, with the runtime's merged request rate as the shared-resource number: ordinary documents' per-range time against M's control | as C1 |
| C3 cleanup | — | `cleanup.sh`: 0 everywhere | — | leftovers |

Pass: C0 reported with its branch **before** I1 starts; C1's wall under its branch's floor + 10 % with the counts
equal and no kill, refusal or starvation. A C0 result in branch B ends this design at section 2's lever (Q3) with
the runner change deferred: the honest outcome, not a failure of the measurement.

## 9. Units (one job, input, output, failure state) and size

| Unit | Job | Input | Output | Failure state | Size |
|---|---|---|---|---|---|
| I0 | this enumeration (section 1) and C0 (section 8), reviewed before any code | the code, the runtime log | sections 1, 2, 8 | a writer missed → added before I1; C0 in branch B → stop after I0 | this document; C0 one day of lab time, no code |
| I1 | the dispatcher: d/f, the index pool, completion, the frontier fold, the origin with sibling cancel | `Runner.run`, `lookahead` (`next := d`) | the loop replaced; run-end line | the pins of section 7; a sibling that cannot be cancelled within `StopTimeout` → the drain-failure path (purge) | 3-4 days |
| I2 | index grants in `ChildBudget` (`tryIndex`, non-preemptable), `adopt` restated | `budget.go` | grants | the over-B transient named and counted | 1 day |
| I3 | the per-run journal registry and the sibling rule in `Compensate` | `forkindex` `New`/`Compensate`, `ProcessSidecar.Index` | spared ids | a registry read error → compensation deletes nothing of that attempt and the purge owns it (never deletes blindly) | 1-2 days |
| I4 | pins and mutants (section 7), the broken pins replaced | I1-I3 | green, every mutant killed | — | 2 days |
| I5 | L26 text, the rebase prompt, the invariant verification entry | I1-I3 | docs | — | half a day |
| I6 | review: sol on everything; **one astra pass on I1 + I2 only** with one question: "can the dispatcher, the sibling cancel with per-attempt compensation, the non-preemptable grants and the grant promotion on frontier advance deadlock, leave the run's count idle, double-compensate a sibling's point, or dispatch after the origin under any completion or cancel order?" | I1-I5 | SHIP | two rounds max; round two records the remaining risk | 1-2 days |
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
- Q5 Shared ids across siblings: compensation spares sibling-journalled ids (recommended) or the gateway refuses a
  sibling's duplicate id (a TOC-content duplicate would then fail the run)?
- Q6 Lifecycle rows of a run change from range order to completion order (the progress percent and the Steps set
  do not). Acceptable, or must the index Steps be emitted at the frontier (delayed, in order)?
- Q7 B = 5 is shared by runs, look-ahead canonicals and now index children; with five runs in flight no second
  index child fits. B is the GPU-memory sizing (0.6-1.65 GiB per child): re-derive it from the GPU's free memory, or
  leave it and accept that index parallelism is an alone-run gain?
- Q8 `vision_slots` / `index_slots` (reportedly 3): keep? With 1 the design is inert for vision ranges.

## Impact checked

- `codegraph callers`: `Runner.indexRange`, `CompleteRange` (4 definitions), `foldMetadata`, `ProcessSidecar.Index`
  (29), `Runner.Run` (forkrun: `runForkDocument` + tests), `holdTenant`, `lookahead.take`, `lookahead.admit`,
  `PurgeDocument` (14 definitions), `Gateway.Compensate`, `TaskCheckpoint`. `codegraph impact Runner.run` (44).
- Serena `find_referencing_symbols`: `Progress` (`Run`, `run`, `lookahead_test.go:715`), `IndexAttempt` (every
  entry, fake and test listed in section 1).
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
  (`next` → d), `budget.go` (`tryIndex`, `adopt`), `sidecar.go:204-345` (registry wiring), `forkindex/gateway.go`
  (`New`) and `state.go:252-286` (`Compensate`), `fork_document.go:91-113` (the registry collaborator), the tests of
  section 1.2, the L26 text; nothing in the sidecar.

## Hard facts of the brief, checked

| Brief | Verdict |
|---|---|
| runner keeps the index in range order, `runner.go:395-398` | VERIFIED |
| look-ahead `started[j]` at `:259`; take/fill `:113-145` | `started[j]` `:259` VERIFIED; `take` is `:110-147`, `fill` `:164-234` (offset only) |
| `ProcessSidecar.Index` `:212` shared, `:223` vision lease, `:253`/`:360` tenant lock | VERIFIED |
| `VisionSlots` lab 3, code default 1 | code default 1 VERIFIED (`fork_sidecar_config.go:356`); lab 3 **UNVERIFIED by this session** (not in the repo template; live config not found read-only) |
| index Σ 26,715 s, avg 261.9, child HWM ~3.4 GiB, canonical Σ 8,021 s | VERIFIED from `steps.tsv` / `result.json` |
| composite 6.38 GiB during index; floor ~26,990 s; prod 7,991 s | not recomputed here (v3.2's numbers; 26,991 s reproduced by r3 round 2) |
| "GPU encoder single process" as a candidate bottleneck | the runtime **is** single-process and synchronous (VERIFIED), but its GPU is ~6 % busy during the loop (VERIFIED); whether its CPU-side service time or the client's turnaround is the 0.58 s is UNMEASURED (C0) |
