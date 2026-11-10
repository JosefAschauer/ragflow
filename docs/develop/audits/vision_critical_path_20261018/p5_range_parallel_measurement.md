# Measurement M: range look-ahead K and C (P5, 2026-11-09/10 UTC)

Design: `p5_range_parallel_design.md`, section "Measurement M" and R2-4. Binary f3c5c140 (merge 1433c17c7) in
`ragflow-go-app-{api,ingestor,admin}-1`; no code was changed. Raw samples, ledgers, step logs, ingestor logs and the
scripts are in `p5_measurement_m/` (one folder per state; `scripts/` holds the driver, sampler, analysis and watchdog as
run from the session scratchpad).

## Result in one paragraph

Alone, one look-ahead slot is enough: K=2, C=1 takes the 24-range document from 2,210 s to 1,314 s (-41 %), with zero
index idle time, and K=3/C=2 or K=4/C=3 gain nothing more (1,321 s and 1,327 s). The binding limit is GPU memory, which
the design did not count. A Docling canonical child takes up to about 1.6 GiB of GPU memory, and the lab GPU is shared
with jina-hf-runtime, vLLM and production's ragflow_server (15,773 MiB held before any run). With five documents, K=3/C=2
filled the GPU (24,018 MiB) within 100 s, and two documents failed with CUDA out of memory (one of them the measured
document). K=2/C=1 with five documents completed, but peaked at 23,980 MiB, 38-135 MiB below the OOM point.
The OOM run read 24,018 MiB in nvidia-smi, and CUDA reports a usable capacity of 23.55 GiB = 24,115 MiB. There was
no headroom. The control (K=1, C=0) with five documents peaked at 22,577 MiB.
**Recommendation: keep K=1, C=0 deployed (restored). K=2, C=1 is the value to turn on once the GPU memory of
canonical children is bounded** (see the recommendation section).

## Setup

- Throwaway dataset `m-range-1794264706` (`4e48641e…`, tenant 18ae692a…), created through the API from the TCM dataset
  body (`scripts/dataset_create_body.json`): Docling, `enable_vision_rag`, jina-embeddings-v4 `@default@HuggingFace`,
  `vision_quantization` none, SPLADE sparse, chunk 512, a real newline delimiter, `vision_adaptive_scope` on. The
  differences from TCM are deliberate: graphrag, raptor, artifact enrichment, the visual graph and TOC extraction are
  off. These are post-range stages or model calls that the brief forbids, and they are not part of the
  canonical/index loop. The lab's `chat_model` is `stub`.
- Measured document: a copy of `fb0d696d` (3,895,885 bytes, byte-equal size, read from lab MinIO). The page limit
  came from the document's fork config through the API (PATCH `pages [[1,144]]`, `task_page_size 6`), not from a
  pre-cut PDF. Ledger: 24 ranges, `0-6 … 132-138, 138-143` (the last range has 5 pages, so 143 pages were parsed).
- Load: copies of four other TCM PDFs (`0285b39d` 3.4 MB, `1c50b25c` 4.0 MB, `6d92223e` 9.3 MB, `81f98549` 13.7 MB),
  each limited to `pages [[1,96]]`, `task_page_size 6`: 16 ranges each. All five were admitted in one POST.
- Every state started with a config write (byte-exact original for K=1, C=0; two added lines otherwise), an ingestor
  recreate, and a check that the startup config dump showed the values. It then ran `POST /documents/ingest
  {"run":1,"delete":true}` and waited until every task reached a terminal status. No other ingestion task was active
  before any state.
- Live config facts that differ from the design's hard facts: `index_slots: 3`, `vision_slots: 3` (the design says 1),
  `ingestor.concurrent_workers: 5`.

## Metric definitions

- Per-range wall: the difference between consecutive `index a-b` step times (`ingestion_task_log.create_time`, ms).
  Task wall: from `ingestion_task.create_time` to `update_time`.
- Index idle: `t(canonical step i) − t(index step i−1)`. The index loop emits the canonical step when it takes range i,
  so in the sequential control this equals the canonical duration. With look-ahead, 0.0 means the result was already
  waiting. It does not measure how long the canonical call took.
- Index time: `t(index step i) − t(canonical step i)`.
- Memory: **`memory.peak` does not exist on this host's kernel (5.15)**. Memory is the maximum of the ingestor
  cgroup's `memory.current`, read every 1 s from the host cgroup (`memory.stat` shmem logged too). The /tmp tmpfs is
  charged to the same cgroup.
- CPU: the `cpu.stat usage_usec` delta divided by wall time (average cores), and the highest 5 s interval.
- GPU: host `nvidia-smi`. Total `memory.used` is sampled every 1 s (states 2-7; state 1 has only the 5 s
  snapshot). Per-process memory of ingestor children (host PIDs matched against `docker top`) and utilisation are
  sampled every 5 s. `/tmp` (`df`) and the number of children are also sampled every 5 s.

## States

Measured document `5f6d7bf8` (24 ranges) unless noted. "Children max" counts every sidecar child: canonical and index
mode run the same command line (`/sidecar/canonical.py`), so the loaded figures include index children. C is lab-wide
(the deployed semantics): in the loaded states, the four other documents also try look-ahead, so the slots are shared.
At (2,1) the measured document got 12 look-ahead calls and 22 tries without a slot (median idle 0, mean 24 s).

| State | Task wall | Per-range mean | Index mean | Idle mean (sum) | Mem max | /tmp max | CPU avg / max 5 s | GPU total max | Ingestor GPU max (5 s) | Children max | Look-ahead (calls / tries without slot / try errors) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 control alone (K1 C0) | 2,209.8 s | 90.5 s | 49.4 s | 41.1 s (945.7 s) | 3.62 GiB | 5.7 MiB | 0.97 / 2.09 | 17,424 MiB (5 s) | 1,646 MiB | 1 | no line (sequential path) |
| 5 K2 C1 alone | 1,313.9 s | 51.4 s | 51.3 s | 0.0 s (0.0) | 5.03 GiB | 9.5 MiB | 1.69 / 2.85 | 18,423 MiB | 2,640 MiB | 2 | 23 / 0 / 0 |
| 2 K3 C2 alone | 1,321.4 s | 51.7 s | 51.6 s | 0.0 s (0.0) | 7.31 GiB | 12.7 MiB | 1.71 / 3.40 | 20,076 MiB | 3,636 MiB | 3 | 23 / 0 / 0 |
| 7 K4 C3 alone | 1,326.6 s | 51.7 s | 51.7 s | 0.0 s (0.0) | 9.27 GiB | 16.8 MiB | 1.71 / 4.97 | 21,738 MiB | 3,474 MiB | 4 | 23 / 0 / 0 |
| 4 control loaded (5 docs) | 2,557.3 s | 102.7 s | 58.1 s | 46.6 s (1,072.0 s) | 10.97 GiB | 34.2 MiB | 3.58 / 7.71 | 22,577 MiB | 6,096 MiB | 5 | no line |
| 6 K2 C1 loaded (5 docs) | 2,197.0 s | 84.1 s | 64.4 s | 24.2 s (557.2 s) | 12.61 GiB | 38.0 MiB | 4.27 / 8.17 | **23,980 MiB** | 4,768 MiB | 6 | 12 / 22 / 0 |
| 3 K3 C2 loaded (5 docs) | **FAILED** after 100 s | – | – | – | 14.99 GiB | 44.3 MiB | 5.61 / 8.84 | **24,018 MiB** | 8,200 MiB | 7 | 0 / 1 / 0, failed |

All five documents, loaded states (per-range mean / task wall / index mean):

| Document (ranges) | Control loaded | K2 C1 loaded |
|---|---|---|
| 5f6d7bf8 main (24) | 102.7 s / 2,557 s / 58.1 s | 84.1 s / 2,197 s / 64.4 s |
| 32cac6a5 Abbate (16) | 114.2 s / 1,848 s / 61.9 s | 110.2 s / 1,797 s / 67.8 s |
| b08a6320 Wong (16) | 105.4 s / 1,714 s / 55.0 s | 94.0 s / 1,551 s / 59.3 s |
| ce8a6425 Duke (16) | 109.8 s / 1,784 s / 60.4 s | 83.2 s / 1,392 s / 65.5 s |
| 4fa39c25 Bertschinger (16) | 105.2 s / 1,765 s / 58.4 s | 94.5 s / 1,614 s / 69.2 s |

Look-ahead counters, K2 C1 loaded (calls / tries without slot): Duke 10/8, Wong 5/18, Bertschinger 7/18, Abbate 3/24,
main 12/22; try errors 0, failed false. All five documents finished 01:44:05 (control loaded: 00:43:36; both started
within a minute of admission).

## First question: does a Docling canonical child use the GPU?

**Yes.** In the control, canonical child PID 720747 (range 0-6, `/sidecar/canonical.py`) held 994 MiB and then 1,646 MiB.
Across all states, canonical children reached 1,460-1,646 MiB at peak. Index children (the same script in index mode)
held 548-740 MiB with utilisation up to 64-95 %. GPU utilisation averaged 3-10 % per state, so the cost is memory, not
compute. The design's hard fact ("GPU 0 %" during the 6.6 h run) is stale for memory. Free GPU memory before any run:
24,576 − 15,773 = 8,803 MiB as nvidia-smi reports it. The OOM message reports a capacity of 23.55 GiB, so about 8.3 GiB
is actually usable. That memory is shared with jina-hf-runtime (pid 1614719, 8,056 MiB), vLLM (7,096 MiB) and the
production `ragflow_server` (600 MiB).

## Claims

| Claim | Verdict | Evidence |
|---|---|---|
| The chosen (K, C) reaches idle ≈ 0 alone | **PASS** for every look-ahead state | Idle 0.0 s on all 23 transitions at (2,1), (3,2) and (4,3), against 41.1 s per range in the control. Canonical (41 s) is shorter than index (49-52 s), so one look-ahead call keeps the index busy. |
| Five documents: memory peak < 20 GiB with headroom | PASS for RAM at (2,1): 12.61 GiB. (3,2) reached 14.99 GiB within 90 s with 7 children, which is marginal before the run failed. | samples.tsv `mem_max_5s`; oom_kill delta 0 in every state |
| Five documents: /tmp peak < 1 GiB with headroom | **PASS** (largest 44.3 MiB of 1,024 MiB) | samples.tsv `tmp_used_kb` |
| Five documents: GPU memory within the budget (added by M's first question) | **FAIL** for every C > 0. (3,2): CUDA OOM, 2 of 5 documents FAILED. (2,1): 23,980 MiB, 38-135 MiB below the OOM point. The control is at 22,577 MiB, about 1.5 GiB below it. | `s3-k3c2-loaded/ingestor-log-filtered.txt`; samples `gpu_used_max_5s` |
| The other documents' per-range time does not grow vs control | **PASS** for wall time per range (all four documents faster: −4 % to −24 %). The index step itself got slower: +4.3 to +10.8 s per range (+7 to +18 %), because the look-ahead children compete with the index children on the GPU and CPU. | Loaded table above |
| Bound on children: heads + C | **Holds**: 7 children at (3,2) = 5 heads + 2; 6 at (2,1) = 5 + 1; alone K children | children max; look-ahead counters (one document took both slots at (3,2)) |
| Cleanup after an origin error (U1, D2, D4) | `/tmp/docling` empty after every run, the failed one included; no sidecar child left after the failed run; the failed documents' look-ahead lines report `failed: true` after `stop()` reaped them. The Kvrocks slot keys could not be inspected (the app's Kvrocks namespace was not reachable with the container password), so explicit release (D4) is **not verified** here. | `*/tmp_after.txt`, `docker top` after s3 |

## Recommendation

- **Deployed now: K=1, C=0** (restored byte-for-byte, see below). On this host with five ingestor workers, any C > 0
  removes the GPU headroom. A look-ahead child killed by CUDA OOM becomes the run's origin error, which is the R2-4
  failure mode, with GPU memory in place of RAM or /tmp. It also puts memory pressure on the GPU processes that are
  shared with production. None of them logged an error during the two near-full events: `jina-hf-runtime`,
  `jina-reranker-m0` and `ragflow_test` were checked read-only with
  `docker logs | grep -i 'out of memory|cuda|error'`.
- **Value to enable: K=2, C=1.** It gives the whole alone-case gain (−41 % wall time, idle 0) with one extra child. K=3
  and K=4 add memory (+2.3 and +4.2 GiB RAM, +1.6 and +3.3 GiB GPU) and no speed, because the index (about 51 s) is the
  bottleneck once canonical (about 41 s) runs ahead.
- **Condition for turning it on (a design gap, not fixed here):** a bound on canonical GPU memory. The design counts
  RAM and /tmp per child but not GPU memory. Options for the design owner: count look-ahead slots against a GPU
  budget, run Docling canonical on the CPU (GPU utilisation was 3-10 % on average, so the GPU barely speeds it up;
  not measured), or run four workers. With four workers, K=2/C=1 would have five children at most, the same as
  today's measured control peak (22,577 MiB). That figure comes from arithmetic, not from a run.

## Anomalies and findings

1. **GPU memory was not in the design's bound** (above). It is the main finding of M.
2. **Error attribution:** under the same CUDA OOM event, one document's task message carries the CUDA text, while the
   measured document's says only `canonical: canonical transport: processor failed: docling_partial`. An operator
   reading that task would not learn that the cause was GPU memory.
3. **G5 leak quantified:** after every alone run of 24 ranges, /tmp held 25 `canonical-*` directories (one per index
   call plus one). After the loaded runs it held 93. They are small (/tmp at about 2 MiB at rest) and are cleared by
   the recreate. The per-call Docling directories (U1) were always removed.
4. **The design's timing fact has the stages swapped:** pages 1-143 of `fb0d696d` ran at 41 s canonical + 49 s index
   (90 s per range). The real 168-range run of 2026-11-09 (task `94c7401a…`, its step log) agrees on the order:
   canonical median 45 s, p90 51 s, max 73 s; index median 99 s, p90 130 s. Canonical was longer than index in **0 of
   167** ranges. Ranges 0-23 of that run (canonical median 50 s, index 108 s) are representative of the book, so
   the 24-range subject does not understate canonical. Its index was slower than here because four other documents
   ran at the same time until 09:51 (`ingestion_task` rows `f946453d…`, `f6cb7139…`, `d1364529…`, `f437e7c3…`,
   `98f51b90…`). K=2 is enough wherever canonical ≤ index, which held for every range of the whole book. The design's
   claim of about 1.9 h for the book is then index-bound: 168 × about 50 s alone is about 2.4 h.
5. **`memory.peak` is unavailable** (kernel 5.15); the memory peaks are 1 s samples and can miss shorter spikes. The
   same holds for GPU: the 1 s watchdog of state 6 (threshold 23,500 MiB) missed the 23,980 MiB spike that the
   sampler recorded at 01:08:38. That spike lasted at most one sample.
6. **(3,2) loaded was stopped by hand** at 23:56:40 after the two OOM failures (`documents/stop` for the remaining
   three). (2,1) loaded was not stopped.
7. Ledger: `pages [[1,144]]` produced 143 pages (last range 138-143) and `[[1,96]]` produced 95.

## Restore and cleanup

- Config: `/home/jo/rf/config_go/service_conf.go-lab.yaml` rewritten from the session copy taken before the first
  change. `cmp` reports identical bytes, sha256 `502ce27e…43ed` (same as before), and the mode is still 640. The
  ingestor was recreated at about 02:08 UTC; its startup dump shows no `canonical_*` key, and the file in the
  container has none.
- Throwaway: 5 documents deleted (`deleted: 5`), then the dataset (`success_count: 1`). Afterwards: 0 document,
  knowledgebase, `fork_dataset_profile`, `fork_document_config` and `task` rows; 0 text points for the dataset in
  `ragflow_18ae692a…`; vision collection 404; 0 MinIO objects under `4e48641e…/` (`cleanup/`).
- Real datasets (TCM, Psychology, music) and production were not written to.
