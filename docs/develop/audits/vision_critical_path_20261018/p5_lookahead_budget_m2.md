# Measurement M2: look-ahead under the child budget (P5, 2026-11-10 UTC)

Design: `p5_lookahead_gpu_bound_design.md`, section "Measurement M2". Binary 40983357 (merge ec50787d8) in
`ragflow-go-app-{api,ingestor,admin}-1`. No code was changed. Raw samples, step logs, ingestor logs, the restore and
cleanup proof, and the scripts are in `p5_measurement_m2/` (one folder per state; `scripts/` holds the driver,
samplers, watchdog and analysis as run from the session scratchpad). The harness is M's (`p5_measurement_m/scripts`)
with a 1 s GPU/children sampler and a staggered mode added.

## Result in one paragraph

The budget path ran and nothing failed. Alone, (K2, C1, B5) behaves as M's K2/C1: 23 look-ahead calls, idle 0.0 s,
1,316 s. Staggered, the fifth run's entry preempted the one look-ahead in flight (`preempted 1`). All five documents
COMPLETED with no CUDA OOM, and the GPU peaked at 22,219 MiB. Five at once, also `preempted 1`, all COMPLETED, no CUDA
OOM. Two gates fail as written, and neither failure comes from a look-ahead child:
(a) staggered: 31 consecutive 1 s samples show 6 sidecar processes. The sixth is the fifth document's **plan** call,
which the code runs before the run enters the budget. It held no GPU memory.
(b) five at once: one 1 s sample read 23,379 MiB, above the 23,089 MiB gate. That was when the five heads' first
canonical calls ended together, with five runs in the budget and no look-ahead possible.
The other documents' per-range time with five at once is 0.1-0.7 s (0.1-0.6 %) above M's loaded control, which fails
"not above" by a margin within one run's spread.

| State | Gate | Verdict |
|---|---|---|
| 1 alone | idle mean ≤ 2 s | **PASS** (0.0 s) |
| 1 alone | look-ahead calls ≥ 20 | **PASS** (23) |
| 2 staggered | preempted ≥ 1 (sum of five run-end lines) | **PASS** (1) |
| 2 staggered | all five COMPLETED | **PASS** |
| 2 staggered | no CUDA OOM | **PASS** (0 lines, oom_kill delta 0) |
| 2 staggered | GPU children ≤ 5 in every sample except single-sample kill overlaps | **FAIL as written**: 31 samples of 6, 08:39:22-08:39:52Z, not a kill overlap; the sixth is a plan child outside the budget (see Gates) |
| 2 staggered | GPU used max ≤ 23,089 MiB | **PASS** (22,219 MiB) |
| 3 five at once | all five COMPLETED | **PASS** |
| 3 five at once | no CUDA OOM | **PASS** |
| 3 five at once | GPU children ≤ 5 | **PASS** (max 5, 0 samples over) |
| 3 five at once | GPU used max ≤ 23,089 MiB | **FAIL**: 23,379 MiB in one 1 s sample at 09:18:49Z, with five runs and no look-ahead (see Gates) |
| 3 five at once | other documents' per-range time not above M's loaded control | **FAIL as written, marginal**: +0.1 to +0.7 s per range (table below) |

## Setup

- Config: `fork_sidecar.canonical_parallel 2`, `canonical_lookahead_slots 1`, `canonical_lookahead_children 5`
  (B written explicitly), added as four lines after `vision_slots: 3` by `scripts/setconf2.py`. Before the first
  change, the live file `/home/jo/rf/config_go/service_conf.go-lab.yaml` was copied byte for byte (`cp -p`; sha256
  `502ce27e…43ed`, mode 640). The file was rewritten in place (same inode, mode 640) before every state and the
  ingestor recreated. The startup dump of every state logged `canonical_lookahead_children 5,
  canonical_lookahead_slots 1, canonical_parallel 2, index_slots 3, vision_slots 3` (`*/conf_logged.txt`).
- Throwaway dataset `m2-range-1794298378` (`54adc629…`, tenant 18ae692a…), created through the API from M's body
  (`scripts/dataset_create_body.json`, only the name changed, compared). Docling, `enable_vision_rag`,
  jina-embeddings-v4, SPLADE sparse, chunk 512, `vision_adaptive_scope` on. Graphrag, raptor, artifact enrichment,
  visual graph and TOC extraction are off. The lab `chat_model` is `stub`.
- Documents: byte-equal copies of M's (sizes checked against the lab sources). Page limits were set through the API
  (PATCH `parser_config` `pages`, `task_page_size 6`, verified in `fork_document_config`):

  | ID | Copy of | Pages | Ranges |
  |---|---|---|---|
  | `4dacd93f` main (Zhan) | fb0d696d | [[1,144]] | 24 |
  | `7f152d0f` Duke | 0285b39d | [[1,96]] | 16 |
  | `d0be7f0a` Abbate | 1c50b25c | [[1,96]] | 16 |
  | `9f10a1a6` Wong | 6d92223e | [[1,96]] | 16 |
  | `5bd26af9` Bertschinger | 81f98549 | [[1,96]] | 16 |

- Every state: 0 ingestion tasks CREATED/SCHEDULED/RUNNING/STOPPING before the start (`timeline.txt` "precheck"),
  no `canonical.py` process left in the ingestor, and one `ingestion_task` row per document.
- Staggered (state 2): the four load documents were admitted in one POST. The driver then waited until all four were
  RUNNING and two consecutive 1 s samples showed more than 4 sidecar processes (4 heads + 1 look-ahead), and admitted
  the main document then (08:39:22Z, 31 s after the four).
- GPU baseline before every state: 15,773 MiB (jina-hf-runtime 8,056, vLLM 7,096, production `ragflow_server` 600).
- Watchdog (`scripts/watchdog3.sh`): reads nvidia-smi every 1 s and stops all five documents above 23,500 MiB. It
  **never fired** (no timeline entry, no `watchdog_fired` marker).

## Metric definitions

As in M (`p5_range_parallel_measurement.md`, "Metric definitions"): per-range wall from consecutive `index a-b` step
times, index idle `t(canonical i) − t(index i−1)`, index time `t(index i) − t(canonical i)`, task wall from
`ingestion_task.create_time` to `update_time`, memory = max of the ingestor cgroup's `memory.current` (kernel 5.15 has
no `memory.peak`), CPU from `cpu.stat`. M2 additions (`scripts/sampler1s.sh`, `scripts/analyze1s.py`):

- **GPU used at 1 s**: host `nvidia-smi memory.used`, one reading per second (`samples1s.tsv`). The maximum reported
  is the maximum over these readings.
- **GPU children**: the number of ingestor processes whose command line contains `/sidecar/canonical.py`, read every
  1 s from the host cgroup's `cgroup.procs` and `/proc/PID/cmdline`, with the PID set written per sample. Canonical,
  index **and plan** calls run the same command line, so this count is `children_canonical + children_index` in the
  brief's terms and also includes plan calls; it cannot tell them apart. The `multiprocessing` helper processes
  under a child are counted separately ("all children" = GPU children + those).
- **Kill overlap**: a sample with more than 5 GPU children whose neighbours are ≤ 5 and in which a PID disappears in the
  next sample.
- **Run-end counters**: the `fork canonical look-ahead` info line each run logs at its end (`lookahead_calls,
  tries_without_slot, try_errors, tries_without_budget, preempted, failed`), summed over the state's documents.

## States

| State | Doc | Task wall | Per-range mean | Index mean | Idle mean (sum) | Status |
|---|---|---|---|---|---|---|
| 1 alone | main | 1,316.5 s | 51.6 s | 51.5 s | 0.0 s (0.0) | COMPLETED |
| 2 staggered | main (admitted last) | 2,220.4 s | 89.3 s | 58.0 s | 32.3 s (742.3) | COMPLETED |
| 2 staggered | Duke | 1,793.2 s | 110.4 s | 60.8 s | 49.1 s (737.1) | COMPLETED |
| 2 staggered | Abbate | 1,849.6 s | 114.1 s | 61.8 s | 51.9 s (779.1) | COMPLETED |
| 2 staggered | Wong | 1,724.1 s | 106.0 s | 55.9 s | 49.8 s (747.3) | COMPLETED |
| 2 staggered | Bertschinger | 1,780.8 s | 105.8 s | 59.1 s | 50.0 s (749.7) | COMPLETED |
| 3 five at once | main | 2,257.9 s | 89.6 s | 59.3 s | 32.2 s (741.4) | COMPLETED |
| 3 five at once | Duke | 1,796.1 s | 110.5 s | 61.0 s | 49.1 s (735.8) | COMPLETED |
| 3 five at once | Abbate | 1,852.7 s | 114.3 s | 61.8 s | 52.1 s (781.0) | COMPLETED |
| 3 five at once | Wong | 1,721.9 s | 105.8 s | 55.7 s | 49.8 s (746.7) | COMPLETED |
| 3 five at once | Bertschinger | 1,781.4 s | 105.8 s | 59.1 s | 49.9 s (749.0) | COMPLETED |

| State | Mem max | /tmp max | CPU avg / max 5 s | GPU used max (1 s) | Ingestor GPU max (5 s) | GPU children max | All children max | oom_kill Δ |
|---|---|---|---|---|---|---|---|---|
| 1 alone | 5.82 GiB | 9.0 MiB | 1.69 / 2.40 | 18,423 MiB (08:17:22Z) | 2,640 MiB | 2 | 4 | 0 |
| 2 staggered | 10.92 GiB | 30.5 MiB | 4.12 / 7.06 | 22,219 MiB (09:04:55Z) | 5,626 MiB | 6 (plan child, see Gates) | 10 | 0 |
| 3 five at once | 10.86 GiB | 35.3 MiB | 4.08 / 7.50 | **23,379 MiB** (09:18:49Z) | 6,410 MiB | 5 | 10 | 0 |

Run-end counter lines (calls / tries without slot / try errors / tries without budget / preempted / failed):

| State | main | Duke | Abbate | Wong | Bertschinger | Sum |
|---|---|---|---|---|---|---|
| 1 | 23/0/0/0/0/false | – | – | – | – | 23/0/0/0/0 |
| 2 | 8/0/0/30/0/false | 0/1/0/29/0/false | 1/0/0/28/**1**/false | 0/1/0/29/0/false | 0/0/0/30/0/false | 9/2/0/146/**1** |
| 3 | 8/0/0/30/0/false | 0/0/0/30/0/false | 0/1/0/29/0/false | 1/0/0/28/**1**/false | 0/1/0/29/0/false | 9/2/0/146/**1** |

Five at once vs M's loaded control (`p5_measurement_m/s4-control-loaded`, K1 C0) and M's K2 C1 loaded (no budget),
per-range mean / task wall / index mean:

| Document | M control loaded (s4) | M K2 C1 loaded (s6) | M2 state 3 | Δ per range vs s4 |
|---|---|---|---|---|
| main | 102.7 / 2,557 / 58.1 | 84.1 / 2,197 / 64.4 | 89.6 / 2,258 / 59.3 | −13.1 s |
| Duke | 109.8 / 1,784 / 60.4 | 83.2 / 1,392 / 65.5 | 110.5 / 1,796 / 61.0 | +0.7 s (+0.6 %) |
| Abbate | 114.2 / 1,848 / 61.9 | 110.2 / 1,797 / 67.8 | 114.3 / 1,853 / 61.8 | +0.1 s (+0.1 %) |
| Wong | 105.4 / 1,714 / 55.0 | 94.0 / 1,551 / 59.3 | 105.8 / 1,722 / 55.7 | +0.4 s (+0.4 %) |
| Bertschinger | 105.2 / 1,765 / 58.4 | 94.5 / 1,614 / 69.2 | 105.8 / 1,781 / 59.1 | +0.6 s (+0.6 %) |

With five runs in a budget of five, no look-ahead can start (146 tries without budget). The other four documents run
as in the control, and only the main document gains after they finish: its last 8 transitions have idle 0.0 (8
look-ahead calls). The four load documents' per-range means in states 2 and 3 agree within 0.2 s (Duke 110.4/110.5,
Abbate 114.1/114.3, Wong 106.0/105.8, Bertschinger 105.8/105.8). The +0.1-0.7 s against M's single control run is of
that order. M has one control run, so its spread is not measured. The index means are within 0.7 s of the control,
while M's unbudgeted K2 C1 had +4 to +11 s, so there is no sign of look-ahead competition.

## Gates in detail

1. **State 1.** 23 look-ahead calls for 23 transitions, idle 0.0 s on every one, `tries_without_budget 0` (B=5 is
   live in the process: one run plus one look-ahead fits).
2. **Preemption path (state 2).** Timeline from `samples1s.tsv` PID sets and `steps.tsv`:
   - 08:38:52-08:39:19Z: 4 processes = the four documents' plan calls (no GPU memory).
   - 08:39:20Z: 5 = four heads + Abbate's look-ahead (the only slot, C=1).
   - 08:39:22Z: the main document is admitted. Its plan call starts (PID 2569923) → 6 processes.
   - 08:39:53Z: the plan call ends, and the main run enters the budget (5 runs + 1 look-ahead > 5) and cancels the
     look-ahead. Look-ahead PID 2569338 and plan PID 2569923 are both gone in the 08:39:53 sample, and the main head
     (PID 2573640) has started: 5 processes.

   Abbate's run-end line reports `lookahead_calls 1, preempted 1`. The range reran as the head, the run COMPLETED
   16/16, and there was no try error. So G-e (a preemption surfacing as a non-cancel MySQL error) did not occur in
   either preemption. No ingestor child held GPU memory before 08:40:10Z (`samples.tsv` ingestor_gpu_mib 0), so the
   preempted call never reached the GPU.
3. **Children gate, state 2, FAIL as written.** The 31 samples with 6 processes (08:39:22-08:39:52Z) are not kill
   overlaps: every sample has the same six PIDs. The sixth is the fifth document's **plan** call.
   `forkrun.Runner` calls `r.Sidecar.Plan` (`internal/ingestion/forkrun/runner.go:306`) before
   `r.Children.enter()` (`runner.go:384`), so the plan child is outside the child budget by construction. The same
   happens to the four load documents at 08:38:52 (4 plan children for 28 s) and to all five in state 3 (5 plan
   children, 09:17:45-09:17:56Z). The plan child held no GPU memory in any 5 s per-process sample, and GPU used stayed
   at the 15,773 MiB baseline throughout the 31 s. So the bound the gate protects (GPU memory) held. The count the
   gate measures did not, because the process count cannot tell a plan call from a canonical or index call. Whether
   the gate should exclude plan calls or the budget should count them is the design owner's call (recorded as gap
   G-f below).
4. **GPU gate, state 3, FAIL.** One sample: 23,379 MiB at 09:18:49Z, with 18,425 the next second, and the watchdog
   (23,500) did not fire. At that moment all five runs' first canonical calls (range 0-6) were ending: `canonical
   0-6` steps at 09:18:49.70, 49.78, 50.24, 53.20 and 59.23. The 1 s sample shows 3 canonical processes, two having
   just exited, and the GPU reading had not yet dropped. The five plan calls end within one second of each other, so
   five canonical children (about 1.6 GiB each, the same 1,646 MiB seen in M) load together. Five runs fill B=5, so
   no look-ahead could be running then. The counters confirm it: the state's only look-ahead, Wong's, was preempted
   between the 09:17:56 and 09:17:57 samples (see 5). This is gap G-a of the design (five runs without look-ahead),
   at a higher reading than M's control showed (22,577 MiB, also 1 s readings, also five documents admitted at once).
   The difference is most likely how closely the five first canonical calls lined up; it is not explained by
   look-ahead. Headroom to the CUDA capacity (24,115 MiB) was 736 MiB.
5. **State 3 preemption.** All five runs started at 09:17:26Z. Wong's plan call ended first, its run entered and its
   look-ahead was granted. The remaining runs entered within the same second (all five PIDs change between the
   09:17:56 and 09:17:57 samples), the over-budget entry cancelled it, and no 1 s sample shows a sixth process. Wong:
   `lookahead_calls 1, preempted 1`, COMPLETED 16/16.
6. **No CUDA OOM** in any state: no `out of memory` or `CUDA error` line in `ingestor-log-full.txt`, oom_kill delta
   0, every task message clean (`document_msgs.tsv`: progress 1, no message). The look-ahead `failed` flag was false
   on all 11 run-end lines.

## Deviations and anomalies

1. **B was written explicitly** (`canonical_lookahead_children: 5`), as the brief allows; it equals the default.
2. **The staggered trigger** fired on the GPU-children count (4 running documents, 5 processes in two consecutive
   samples), as the brief specifies, because no per-call "granted" line exists. The process it saw was Abbate's
   look-ahead, which the run-end line confirms (Abbate made the state's only look-ahead call).
3. **Plan calls are sidecar children outside the budget** (gate 3; new gap **G-f**: the budget counts a run from
   `enter`, after its plan call, so up to `concurrent_workers` plan children can coexist with B budgeted children).
   In these runs plan children held no GPU memory.
4. **The five-at-once GPU peak** (gate 4) is not caused by look-ahead and is above M's control figure. It reinforces
   G-a: the five-runs-without-look-ahead peak is closer to the CUDA limit (736 MiB headroom) than M measured
   (1.5 GiB).
5. **G5 leak, unchanged from M:** after the alone run /tmp held 25 `canonical-*` directories, after each five-document
   run 93. `/tmp/docling` was empty after every state (`*/tmp_after.txt`). The recreate clears them.
6. **Startup dump:** with the restored file, the dump of `fork_sidecar` lists no `canonical_*` key (only set keys are
   printed); the code defaults K=1, C=0, B=5 apply (`internal/server/config/fork_sidecar_config.go:274`). That is
   the same as M's restore and as before M2.
7. The first wait helper of state 1 ended on its time bound before the state finished. The driver itself was
   unaffected; its timeline is continuous.

## Restore and cleanup

- **Config** (`p5_measurement_m2/restore/restore.txt`), 09:56:03Z, with 0 active ingestion tasks:
  - `setconf2.py … restore` wrote the session copy in place; `cmp` reports identical bytes.
  - sha256 `502ce27e0f00581a85bd4747ecd9fb226e6fa4fc561a8ef559510d52bd7243ed` = the original's; mode 640, same inode
    44048605, size 4,663, 0 `canonical_` lines.
  - The ingestor was recreated (started 09:56:04Z). Its startup dump shows `index_slots 3, vision_slots 3` and no
    `canonical_*` key.
  - The file inside the container has the same sha256 and 0 `canonical_` lines.
- **Throwaway data** (`p5_measurement_m2/cleanup/`): before deletion the dataset held 584 text points, a vision
  collection of 871 points and 1,068 MinIO objects. Deleted: 5 documents (`deleted: 5`), then the dataset
  (`success_count: 1`). Afterwards (`verify.txt`, 09:56:48Z):
  - 0 rows in `document`, `knowledgebase`, `fork_dataset_profile`, `fork_document_config`,
    `fork_object_inventory`, `task` and `ingestion_task` for the dataset and its five documents.
  - 0 text points for the dataset in `ragflow_18ae692a…` (lab qdrant-go via its container IP).
  - The vision collection `ragflow_18ae692a…_54adc629…_vision` returns HTTP 404.
  - 0 MinIO objects under `ragflow-go/54adc629…/`; the prefix directory no longer exists.
- No sampler, watchdog or driver process is left running. The TCM, Psychology and music datasets and production
  (`/home/jo/rf/ragflow_p1`, `ragflow_test`, `rf-*`, `localhost:6333`) were not written to.
