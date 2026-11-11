# U2 measurement M: a large fork source beside four ordinary workers (P5, 2026-11-10)

Design: `p5_u2_gate_design.md`, section "M: measurement (after deploy)". Operator go: "Start the parse" (2026-11-10).
Raw evidence: `p5_u2_measurement_m/` (`scripts/`, `control-heavy/`, `m-mixed/`, `bensky-run/`, `cleanup/`).

## Result

| Unit | Verdict | Number | Gate |
|---|---|---|---|
| Control, heavy load (97/71/62/37 MB) | **FAIL** against the claim's 4 GiB margin | non-reclaimable 18.20 GiB, `memory.current` 19.58 GiB of 20 GiB | 16 GiB |
| Control, mixed load (97/37/9/4 MB) | PASS (reference) | non-reclaimable 13.85 GiB | 16 GiB |
| M on `f9478b05` (measured) | **FAIL** | non-reclaimable 17.41 GiB, `memory.current` 19.30 GiB; above 16 GiB for 18 s of 330 s | 16 GiB |
| M on `f9478b05` (extrapolated to 512 MiB) | **FAIL** | 21.17 GiB (extrapolated) | 16 GiB |
| M `/tmp` | PASS | 306 MiB measured, 457 MiB extrapolated | 768 MiB |
| `f9478b05` re-parse | **COMPLETED** 02:27:38Z (9.59 h, 25,395 chunks) | alone: non-reclaimable 8.51 GiB, `/tmp` 262 MiB, GPU 17,434 MiB; `oom_kill 0` | |
| Re-parse of `69f1d25c`, `c804462f`, `99569ec4` | **NOT DONE** | stopped by the design's failure state | |
| Throwaway cleanup | PASS | all tables 0, 0 points, vision 404, 0 objects | |

The design's failure state holds: the measured and the extrapolated non-reclaimable peaks are both above 16 GiB. The other
three large PDFs were not re-admitted. The design goes back to the operator (a lower bound, fewer workers beside a large
one, or source streaming). The heavy control shows a second, independent finding: four ordinary TCM documents of the
upper size range alone reach 18.2 GiB non-reclaimable at 5 workers, with no large document present.

## Hard-fact corrections found during the run

1. **The TCM dataset parses with Docling, not DeepDOC.** `fork_dataset_profile.parser_config.layout_recognize` is
   `"Docling"` for TCM (`415b04a6…`), and so is every one of the four large documents' `fork_document_config`. The
   design's hard fact ("`layout_recognize` unset: Docling's `/tmp` source copy is not on its path") is wrong. Each
   canonical child copies its whole source into the ingestor's 1 GiB `/tmp` tmpfs (`/tmp/docling`, one entry per
   child), so the 768 MiB `/tmp` gate is live for these documents.
2. **A child's kind is not on its command line.** Every sidecar child runs `/lab-python/bin/python -B
   /sidecar/canonical.py` (`internal/ingestion/service/fork_document.go:92`); the mode travels on stdin. The design's
   R2-5c read ("the `canonical.py` mode argument in `/proc/<pid>/cmdline`") cannot work. The kind was assigned after the
   run from the large document's task-log steps (method below).
3. **The stop API takes `document_ids`, not `doc_ids`.** M2's `watchdog3.sh` sent `doc_ids` and would have been answered
   `code 102` had it fired (it never did). The first stop here returned `` `document_ids` is required ``; the watchdog
   and driver were fixed before the mixed run.
4. `memory.stat` `file` includes tmpfs/shmem pages, so the design's `memory.current − file` leaves the `/tmp` copies
   out. The composite `anon + shmem + kernel_stack + pagetables + slab_unreclaimable + sock` is reported beside it; it
   is higher in every window (M: 17.79 vs 17.41 GiB), so no verdict changes.

## Setup

- Lab app stack as deployed; no config change, no recreate. Live config sha256 `88bf101e…` checked before each run
  (`timeline.txt` "precheck"). Ingestor started 2026-11-10T13:14:34Z; its startup dump shows
  `canonical_lookahead_children 5, canonical_lookahead_slots 1, canonical_parallel 2, index_slots 3, vision_slots 3`.
  Before the first run: 0 active ingestion tasks, no sidecar child, GPU 15,773 MiB, `pids.events max 0`, `oom_kill 0`.
- Throwaway dataset `u2m-load-1794330000` (`1f39e14f…`, tenant 18ae692a…), created through the API from M2's body
  (`scripts/ds_create.json`; equal to M2's except the name). Docling, `enable_vision_rag`, jina-embeddings-v4; graphrag,
  raptor, artifact enrichment, TOC off; `chat_model: stub`.
- Load documents: byte-equal copies of TCM PDFs, downloaded through the lab API (sizes compared with the source rows).
  No page limit (M2 used `pages [[1,96]]`); the default `task_page_size` 12 applies. A page limit would not shrink the
  Docling source copy either.

  | Var | ID | Copy of | Bytes | Runs |
  |---|---|---|---|---|
  | DL1 | `b1485831` | `98f51b90` | 97,654,179 | heavy, mixed |
  | DL2 | `9eb2f7a2` | `1ea7cf83` | 71,044,881 | heavy |
  | DL3 | `6e067c7d` | `20fd2866` | 61,747,264 | heavy |
  | DL4 | `eee7a637` | `40c7f184` | 37,122,215 | heavy, mixed |
  | DL5 | `75915636` | `6d92223e` | 9,254,522 | mixed |
  | DL6 | `f287b081` | `1c50b25c` | 4,000,553 | mixed |
  | DL7 | `3c968e60` | `0285b39d` | 3,356,269 | mixed (queued fifth) |

- Harness (`scripts/`, adapted from M2's): `sampler200.py` reads the ingestor cgroup's `memory.current` and the
  `memory.stat` fields `anon, shmem, file, kernel_stack, pagetables, slab_unreclaimable, sock`, and every sidecar
  child's `VmRSS`/`VmHWM` from `/proc/<pid>/status`, every 200 ms (5.0 samples/s observed); `children200.tsv` keeps one
  row per child (first/last seen, max RSS, HWM). `tmp1s.sh` reads `df -k /tmp` and `/tmp/docling` entries inside the
  container about every 1 s. `gpu1s.sh` is M2's 1 s GPU sampler. `keeper.sh` holds the load at the depth in `target`
  (re-admits the longest-idle load document, `run 1, delete true`, polls every 10 s). `watchdog.sh` (1 s, two stages):
  GPU above 23,500 MiB or non-reclaimable above 17.0 GiB (18.5 GiB in the heavy run) stops the load; then 15 s of GPU
  above 23,500 MiB or non-reclaimable above 19.5 GiB stops the large document. `run_m.sh` is the driver.
  `analyze_u2m.py` and `summarize_window.py` produce the summaries.

## Child kinds (method)

The large document's ranges run one at a time (look-ahead returns nil above 128 MiB), so its children never overlap
each other. A child is the large document's `canonical a-b` or `index a-b` child when it lives inside that step's
interval (from the previous step row) and exits within 5 s of the step's log row; its plan child is the only child
that starts after the gate line, lives at most 30 s, exits before the first canonical row and holds at least 1.5× the
source (the request carries the source in base64). Every other child is ordinary. In the M window the large
document's four children are unambiguous (`m-mixed/mwin/summary_m_window.json`):

| Child | PID | Seconds after the gate | Life | VmHWM |
|---|---|---|---|---|
| plan | 46884 | 46.6-51.6 | 5.0 s | 619 MiB |
| canonical 0-8 | 48380 | 55.8-144.1 | 88.3 s | 5,233 MiB |
| index 0-8 (vision) | 61245 | 148.2-257.1 | 108.9 s | 3,120 MiB |
| canonical 8-16 | 76919 | 261.1-334.4 | 73.3 s | 5,249 MiB |
| ordinary (16 children) | | | | median 2,676, max 4,107 MiB |

The 46 s between the gate line (16:52:24.042Z) and the plan child are the source read (`SourceBytes`, 270 MB) and
its encoding in the Go process.

## Control, heavy (`control-heavy/`)

DL1-DL4 admitted at 16:15:59Z, all four RUNNING at 16:16:09Z (`control_start`); stopped by hand at 16:24:52Z, before
the large admission (see Deviations). Window 522 s.

- Non-reclaimable peak **18.20 GiB** at 16:17:36Z (composite 18.71 GiB; `memory.current` 19.58 GiB of 20 GiB; anon
  18.10, shmem 0.54, file 1.38 GiB). Above 16 GiB for 14.2 s. Five children at the peak (four heads and one look-ahead),
  VmRSS 3.0-3.4 GiB each. The ramp went from 12.7 to 19.3 GiB `memory.current` in 16 s, at the first synchronised
  canonical range of all four documents.
- `memory.events`: `oom 0, oom_kill 0`. `/tmp` 328.6 MiB (5 Docling entries). GPU max 22,727 MiB (5 children).
- Child VmHWM: 29 children, median 2,747 MiB, max 4,123 MiB.

## Control, mixed (`m-mixed/`, `control_start`..`control_end`)

DL1, DL4, DL5, DL6 RUNNING from 16:26:37Z to 16:51:37Z (1,500 s); every 10 s keeper sample in the window shows 4
RUNNING (`keeper.tsv`). DL5 completed just after the window and was re-admitted at 16:51:55Z.

- Non-reclaimable peak **13.85 GiB** (composite 14.10, `memory.current` 15.68 GiB), at the start burst. Never above
  16 GiB.
- `/tmp` 153.1 MiB (5 entries). GPU max 22,047 MiB. Children: 100, VmHWM median 3,013 MiB, max 4,156 MiB; up to 6 seen
  in one 200 ms sample (one exiting while its successor starts).

## M on f9478b05 (`m-mixed/`, window `mwin/`)

- 16:51:37Z: target raised to 5 (4 RUNNING beside the large one, 1 queued). 16:51:37-16:52:08Z: the large admission
  (`POST /documents/ingest run 1, delete true`, which purged its 2,603 old chunks) took 31 s; meanwhile the keeper filled
  the fifth worker with load. 16:52:23Z: DL7 was stopped by hand to free a worker; 16:52:24.042Z: the gate line
  ("fork profile: large source waits for the large-source gate", `size 270257515`), the gate was free.
- Window: from the gate line to the watchdog's stage 1 at 16:57:53Z (330 s): plan, canonical 0-8, index 0-8,
  canonical 8-16. Four load documents RUNNING in every keeper sample of the window (`keeper.tsv`).
- Non-reclaimable peak **17.41 GiB** at 16:57:53.226Z, inside canonical 8-16 (composite 17.79; `memory.current` 19.30
  GiB; anon 17.31, shmem 0.41, file 1.89 GiB). Above 16 GiB in 91 samples (18 s) from 16:54:40Z. Children at the
  peak: the large canonical child at 5.13 GiB VmRSS and four ordinary at 2.1-2.9 GiB.
- `memory.events`: `oom 0, oom_kill 0`. `/tmp` **306.1 MiB** (4 entries). GPU max 21,156 MiB.
- Increment over the mixed control: non-reclaimable +3.56 GiB, anon+shmem +3.69 GiB.
- **Extrapolated (design F8c)**: 13.85 + 3.687 × 536,870,912 / 270,257,515 (1.9865) = **21.17 GiB non-reclaimable**
  (composite 21.42 GiB), above the 20 GiB limit itself. `/tmp` extrapolated the same way: 153.1 + 152.9 × 1.9865 =
  **457 MiB** (extrapolated).
- Against the heavy control the formula only gets worse (18.20 GiB before any increment).
- Watchdog stage 1 fired at 16:57:53Z (non-reclaimable 18,689,716,224 B, the 1 s read) and stopped the five load
  documents (`success_count 5`). Stage 2 did not fire. The large document went on alone.

## The f9478b05 run

**COMPLETED** on 2026-11-11 at 02:27:38Z (`tasks.tsv`). Admitted 16:52:08Z, gate 16:52:24Z; task wall time 34,507 s
(9.59 h). Its 2,603 old 512-token chunks were purged at admission; the new index holds **25,395 chunks** (617,129
tokens, `documents.tsv`), progress 1. All 128 ranges ran both steps: 128 canonical and 128 index children
(`analysis_final.json`, `ledger.tsv`, `steps.tsv`).

- Whole run (gate line to terminal, 34,492 s): the window peak stays the loaded one above (17.41 GiB at 16:57:53Z,
  `memory.current` 19.30 GiB); nothing later came near it.
- Without load (after `load_tasks_zero` 16:58:16Z to the end): non-reclaimable max **8.51 GiB** (`memory.current`
  10.50 GiB, at most 2 children), `/tmp` max **262.2 MiB** (1 Docling entry), GPU max **17,434 MiB** (17:04:37Z).
- Child peaks (VmHWM): canonical max 5,485 MiB (median 5,263, range 24-32), index max 3,327 MiB (median 3,281), plan
  619 MiB; the 18 ordinary load children max 4,107 MiB.
- `memory.events` `oom 0, oom_kill 0` at the end; 0 "CUDA out of memory" lines in the ingestor log for the run;
  watchdog stage 2 never fired.
- Pace without load: about 4.5 min per range (canonical and index sequential, look-ahead K=1 as deployed).
- Driver note: its final "load stop" answered 404 because the load documents had already been stopped at 16:57:53Z by
  watchdog stage 1; harmless.
- Dumps: `p5_u2_measurement_m/m-mixed/` (`analysis_final.json`, `documents.tsv`, `tasks.tsv`, `ledger.tsv`,
  `steps.tsv`, `children200.tsv`, `document_msgs.tsv`, `ingestor-filtered.txt`, `phases.tsv`, `timeline.txt`). The
  200 ms and 1 s sample series (`mem200.tsv` 22 MB, `samples1s.tsv`, `tmp1s.tsv`) stay in the session scratchpad and
  are not committed; every number above is derived from them by `scripts/analyze_u2m.py` or an `awk` max over the
  named window.

## Re-parse of the other three

Not done: the failure state above stops their re-admission. `69f1d25c`, `c804462f` and `99569ec4` keep their 512-token
index (no admission was sent; their `ingestion_task` rows are unchanged).

## Cleanup

Done at 17:11Z (`p5_u2_measurement_m/cleanup/`), while the large document ran (the throwaway is a separate dataset):
7 documents deleted (`deleted: 7`), then the dataset (`success_count: 1`). Afterwards: 0 rows in `document`,
`knowledgebase`, `fork_dataset_profile`, `fork_document_config`, `fork_object_inventory`, `task` and `ingestion_task`
for the dataset and its seven documents; 0 text points for `kb_id 1f39e14f…` in `ragflow_18ae692a…` (lab qdrant-go,
172.20.0.2); vision collection HTTP 404; 0 MinIO objects and no prefix directory `ragflow-go/1f39e14f…`.
Caveat: the pre-delete counts were already 0 points and 0 `xl.meta` under the prefix (the stopped documents' outputs
had been purged); the pre-delete MinIO 0 is unexplained (the uploaded sources should have been there) and was not
re-checkable after the delete. The post-delete proof stands on its own.

## Deviations from the design

1. Kind from `cmdline` impossible (correction 2); kinds assigned from the task log.
2. `/tmp` read about every 1 s through `docker exec df`, not every 200 ms; `shmem` in the 200 ms stream is the
   continuous proxy (tmpfs pages are shmem).
3. Two controls instead of one. The first (heavy, the four largest ordinary PDFs of the 3-93 MB range) was stopped by
   hand before the large admission: its own peak (18.2 GiB, 19.58 GiB `memory.current`) left no room for a large
   document without an OOM risk to a real document whose index is purged at admission, and the gate's outcome against
   it was decided by construction. The mixed load (97/37/9.3/4.0 MB, then 3.4 MB queued) is the measured control. Most
   TCM PDFs are below 25 MB; four of above 60 MB running at once is the top of the distribution.
4. Control depth 4 RUNNING; M depth 4 RUNNING + 1 queued. With 5 heads the GPU child budget (B=5) leaves no room for
   look-ahead in M, while the control can run one: the control holds up to one more ordinary child, which makes the
   increment smaller, not larger.
5. Both windows include the synchronised start burst (control from the first RUNNING, M from the gate line). That is
   the conservative reading; the heavy and mixed peaks are both inside it, M's is not (it is at canonical 8-16).
6. The M window ends at 330 s (watchdog stage 1), not when `Run` returns. The verdict was already measured (16.30 GiB
   at 16:54:44Z, recorded in `timeline.txt` "DECISION" before the watchdog fired). Index ranges after 0-8 and the late
   canonical ranges ran without load; their alone peaks are in "The f9478b05 run".
7. The large admission ran with the keeper at target 5, so a load document took the fifth worker during the 31 s
   admission; one load document (DL7) was stopped by hand to free it. The large task waited 16 s SCHEDULED.
8. Watchdog stage 1 is at 17 GiB non-reclaimable (18.5 GiB in the heavy run), two-stage (load first, the large one
   only on a persistent breach), instead of M2's single stage on GPU.
9. Load documents without a page limit (M2 used 96 pages) and with `task_page_size` 12.
