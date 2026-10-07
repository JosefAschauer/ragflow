# Gate D6 — real-server evidence (2026-10-06)

## What was run

- Plan: `gate_d6_plan_v3.1.md`. Reviews: `review_gate_d6_plan.md` (Part B, REVISE),
  `review_gate_d6_plan_v2.md` (REVISE) and `review_gate_d6_plan_v3.md` (PROCEED WITH FIXES, folded
  in).
- Base: d0afa85fc. The server binary is the D5 build; the sidecar is bind-mounted live.
- Every scenario went through the real API and NATS, using the audit driver `d6_lab.py`.
- Per-scenario evidence (driver logs and `d6_audit.sh` outputs) is in `d6_evidence/`. Scenarios 2,
  4, 5 and 7b ran from the scripts in `d6_evidence/scripts/`. Scenarios 1, 3, 6 and 8 ran as
  inline `d6_lab.py` commands (dataset, upload, `d6_config.py`, parse-wait, cancel or delete, then
  `d6_audit.sh`), and their logs are in `d6_evidence/`. It holds no
  document text: book text stays in the session scratchpad.
- Production access was read-only throughout. Until 2026-10-06 only the operator-approved Qdrant
  reads (scroll and count, no vectors). On 2026-10-06 the operator stated that read-only access to
  production is always permitted; under that statement this session also ran a MySQL `SELECT`
  (`d6_evidence/prod-oracle-config.md`), `docker inspect` of `ragflow_test`, and an in-memory
  `docker exec` probe in `ragflow_test` (memfd inputs, Tesseract over stdin/stdout, no files
  written; `d6_evidence/ocr-language-parity.md`). Counting that probe as read-only is this
  session's reading of the statement.

## Verdicts

| # | Scenario | Verdict | Evidence |
|---|---|---|---|
| 1 | 3-page outline PDF, Docling | PASS | COMPLETED, one range [0,3). The outline's 3 entries are in the metadata point. Counts are consistent. Self-consistency: SELF-CONSISTENT. |
| 2 | Oracles O1/O2 (DeepDOC and Docling each) | **INCOMPLETE** (parity) / self-consistency below | Comparison tables below. No lab defect is shown; differences without a witness stay UNRESOLVED. |
| 3 | Cancel mid-range | PASS | STOPPED, purged by the sweep within 60 s (ledger, inventory, points all 0). Counts are consistent, the lease is free and NATS shows nothing pending. |
| 4 | Failure in range ordinal 1 | PASS | Ordinal 0 complete and ordinal 1 at progress 0 when the forwarder stopped. The run failed with `fork profile: range 108-120: index: … runtime_failure:gaierror:socket`, the sweep purged it, and the forwarder was restarted. |
| 5 | Rerun with delete (`/documents/ingest`, `delete: true`) | PASS | First run on `s1` (1 chunk): new ledger id `6858d55a…` replaced `487346ea…`. That run's script FAIL came from its MinIO check, which ran `awk` inside the MinIO image where it is absent. The check moved to the host and the scenario re-ran on `o2-docling` (25 chunks, 3 ranges). The chunk-content hash multiset is identical, no old ledger id remains, counts are 25/25/25, and the 25 inventory keys equal the 25 MinIO keys. |
| 6 | Delete | PASS | Nothing remains: rows, ledger, inventory, points, metadata and lease. The knowledge-base counters equal the sums over the remaining documents. The dataset's MinIO prefix holds only the three source PDFs and three objects inventoried by another document; 0 unaccounted (`d6_evidence/s6-audit.txt`). |
| 7a | Crash after the count apply, before `completeTask` | PASS (unit, 8f251ed23) | `TestForkRedeliveryAfterCountsDoesNotDoubleCount`: counts equal one application over a non-zero baseline. Dropping the knowledge-base subtraction gives B+2N. |
| 7b | `docker kill` of the ingestor during the run | PASS | The ingestor was killed after ordinal 0 completed and brought back with `compose up -d`. The task log shows the redelivered run re-indexing range 97–108 (two "indexed 15 chunks" lines), then ranges 109–120 and 121–132 once. COMPLETED 955 s after the kill, consistent with the lease TTL plus redelivery backoff. Counts 39/39/39 with 39 points, 3 completed ledger rows, NATS ack-pending 0. |
| 8 | Unported stage (`raptor.do_raptor`) | PASS | FAILED with "stage not admitted: raptor". Nothing written; lease free. |

## Defects found by D6

1. **Sidecar: every DeepDOC document with figures failed (`side_effect_denied`).** Fixed in
   d0afa85fc and recorded in L19. DeepDOC figure description looks up the tenant's default VISION
   model. Canonical mode's ORM guard denied that lookup with a `BaseException`, so the fork's own
   "no default model" path never ran. Canonical mode now answers the lookup from the task's tenant
   columns, and admission refuses `figure_description` when the tenant has a VISION default. Both
   oracle documents were re-parsed live and completed.
2. **Harness, not lab: the recording read `parser_config` through the mysql client, which escapes
   backslashes.** The newline delimiter arrived as `\n` (two characters), and the recording split
   on `\` and `n`. Fixed in `d6_record.sh`: values travel as base64, and the decoded config must
   equal the config writer's output. This was first reported as a lab defect, and that
   classification was wrong.
3. **Pre-existing sidecar test failures.** Two tests failed already before any D6 change:
   - the CLI test cannot pass inside the approved runtime, so it is skipped there;
   - the vendor origin test compared a host path and inherited another test's project base.
   Both fixed in d0afa85fc.
4. **Scenario script check (S5).** `awk` is absent in the MinIO image, so the script counted 0
   MinIO objects. The check moved to the host and the scenario was re-run on a 25-chunk document.

## Self-consistency oracle (does the lab store exactly what the sidecar produced?)

Recordings by `TestManualRecordTheIndexedRun` used the indexed run's exact scope, read from lab
SQL. They ran twice each, in the ingestor's image and mounts, without network. `d6_selfcheck.py`
compared them with the lab's Qdrant points and MinIO objects in both directions. Every recorded
field except the creation times must be present and equal in the lab, in value and JSON type. The
only fields the lab adds are `available_int` and `text_lexical_generation_kwd`. The dataset's
bucket listing (`d6_audit.sh`) must account for every object: inventoried, or a document's stored
source; and the audit counts the dataset's inventory rows outside that bucket, which must be 0.
Otherwise the self-check fails. The determinism
limit is `create_time` and `create_timestamp_flt`, plus, for DeepDOC, run-to-run variance (below).

| Run | Result |
|---|---|
| s1 (Docling) | SELF-CONSISTENT: ids, every recorded field, and object keys and bytes are equal. |
| O1 Docling | SELF-CONSISTENT after d1c9fd00f: 44 chunks over pages 1–38; 45 objects with equal bytes (`d6_evidence/o1-docling-fixed.md`). The earlier 6-chunk run was a partial conversion (below). |
| O2 Docling | SELF-CONSISTENT after d1c9fd00f: 58 chunks over three ranges; 58 objects with equal bytes (`d6_evidence/o2-docling-fixed.md`). The earlier 25-chunk run was also partial. |
| O1 DeepDOC | **UNRESOLVED.** The two recordings of identical input differ, so the determinism limit cannot be separated from the applier. 28 of 49 chunks are stable across both recordings; all 28 are in the lab with every recorded field equal. Of the lab's other 21 chunks, 20 equal a variant from one recording exactly and 1 (page 7) equals neither. 3 of the 31 id-common chunks differ in `source_blocks_json`. 31 of 49 objects are stable, and all 31 are stored identically. |
| O1 DeepDOC, seeded (05e6f6022) | **UNRESOLVED**, but every lab chunk equals a sidecar output: after a live re-ingest with `random` seeded, all 49 lab chunks and all 49 objects equal recording 1 in every field. Recording 2 differs in 11 chunks: one chunk on pages 22–24 has one more source block and one more space, and the later chunks' block ids shift (`d6_evidence/deepdoc-variance-experiments.md` §5). |
| O2 DeepDOC, seeded (05e6f6022) | **UNRESOLVED**, likewise: 35 of 39 chunks are stable and all 35 are in the lab with every field equal; the lab's other 4 chunks each equal a recorded variant exactly. |
| O2 DeepDOC | **UNRESOLVED**, for the same reason. 37 of 39 chunks are stable; 33 of them are in the lab with every field equal. Stable chunk `5b84827b…` differs only in `source_blocks_json` (block ids shifted by 5, text equal), and 3 stable ids are missing from the lab. Of the lab's 5 chunks outside the stable set, 1 equals a recorded variant. Every unmatched lab chunk differs from a recorded chunk by 1–5 inserted characters (content ratio 0.9988–0.9998); only content-derived fields differ, plus, for one chunk, the page span. 34 of 37 stable objects are stored identically. |

DeepDOC canonical output varies from run to run, even on identical input in the same image: in
text (1–5 characters), in chunk ids and in `source_blocks_json`. With two recordings this cannot be
separated from an applier defect, so both DeepDOC rows stay UNRESOLVED. The pattern points to
variance rather than an applier defect (an applier cannot insert characters), but that is an
inference, not a witness. The tool output is in `d6_evidence/d6-tools-rerun.md`, and the edit
counts against the nearest recorded chunk (`d6_variance.py`) are in
`d6_evidence/deepdoc-variance.md`. The same
variance limits every exact DeepDOC comparison, the production one included.
The source is shown for O1 (`d6_evidence/deepdoc-variance-experiments.md`):
- `PYTHONHASHSEED=0` left a recording pair different. With `random.seed(0)`, 1 of 5 pairs was
  identical; the other 4 differed (both live pairs, O1 and O2, and both single-threaded pairs).
  Single-threaded inference (edit archived in §4) did not remove the variance.
- With `random` and NumPy's global RNG both seeded (§7), three O1 pairs were SELF-CONSISTENT, and
  so were the three cross-pair comparisons: six recordings, one output. The variance comes from code drawing on
  `random` or NumPy's global RNG. On the vendored fork path those draws are the sites of fork
  defect F-D6-2 (other in-process consumers, such as third-party libraries, are not excluded): the unseeded `random.choices` sample for
  `is_english`, and `_assign_column`'s `KMeans` without `random_state` (`pdf_parser.py`
  ~928/~956), which draws from NumPy's global RNG. Their shares are not separated; O2 was not
  re-recorded.
- The seeds were a workaround (they select one outcome of the fork's randomized heuristics) and
  are removed from the sidecar, including the `random.seed(0)` 05e6f6022 committed. The sidecar
  runs the fork's heuristics unchanged, so DeepDOC recordings vary again until the fork fixes
  F-D6-2 and the vendored copy is refreshed. The DeepDOC rows stay UNRESOLVED.

What the evidence settles: in both seeded re-ingests, every lab chunk equals one of the sidecar's
outputs for that input exactly. The unseeded rows above have a few lab chunks that equal no
recorded variant; there two recordings did not capture every variant.

## Production oracles (read-only export; parity verdict INCOMPLETE)

The production configuration was first inferred from points. Read later from production MySQL
(read-only; operator, 2026-10-06: read-only access to production is always permitted;
`d6_evidence/prod-oracle-config.md`), it confirms the layout inferences below: O1 was indexed
with Docling (`task_page_size` 121, one task over pages 1–38, `chunk_token_num` 513,
`toc_extraction` on, table and image context 60); O2 with DeepDOC (vision on, 12-page tasks,
`chunk_token_num` 512, table and image context 0). For O1 the lab config differs: `chunk_token_num`
512 against 513, table and image context 0 against 60, TOC refused against on, `task_page_size` 64
against 121 (both one task). For O2 the lab config equals production (512, context 0) except
vision, which is on in production and refused in the lab; the production code revision was recovered from
dated snapshots and the Docker journal (`d6_evidence/prod-index-revision.md`): O2 ran `b086aeef2`
(refactored executor); O1 ran the pre-fork tree `/home/jo/rf/ragflow` (an uncommitted state
between `4765ff4ee` and `8fc028180`, parse path upstream `d0465ba90`, Docling 2.71.0). The comparison uses `d6_compare.py`, keyed by (first page, ordinal).

| Oracle | Lab layout | In scope prod/lab | Matched keys | Whole-scope text similarity |
|---|---|---|---|---|
| O1 Dividing the Sky (2026-03-09, TOC on, no vision) | Docling | 29 / 30 | 23 | 0.958 |
| O1 | DeepDOC | 29 / 25 | 17 | 0.867 |
| O2 Conquest pp. 97–132 (2026-07-31, vision on) | Docling | 26 / 38 | 24 | 0.842 |
| O2 | DeepDOC | 26 / 25 | 21 | 0.963 |

The Docling rows are from the full-coverage runs after d1c9fd00f. Before it, they read 29 / 3,
3, 0.179 (O1) and 26 / 19, 12, 0.555 (O2), from partial conversions.

Inferences:
- **Layout:** O1 matches Docling better: 0.958 against DeepDOC's 0.867, and `content_with_weight`
  is equal on 6 of 23 matched keys, where DeepDOC matches none. O2 matches DeepDOC better: 0.963
  against 0.842. The earlier inference that DeepDOC matched both came from the partial Docling
  runs.
- **`title_tks`:** differs on every O2 point. Config difference, witness: the stored names.
  Production `docnm_kwd` is `history_/The Conquest Of Civilization -- … .pdf`; the lab's upload
  of that name stored `The Conquest Of Civilization -- … .pdf`, without the folder prefix.
- **No item has a fork-drift witness.** The production revision was unknown when the comparison
  ran; it is now recovered (`d6_evidence/prod-index-revision.md`), but no witness is built. The
  drift inventory
  (`d6_evidence/drift-inventory.md`) lists 252 and 124 candidate commits after the two index
  dates, among them direct chunk-boundary changes (`9b05e5c67` merge_paragraphs, `d4ceeee4e`,
  `776b9371f`, `deb3d0c20`). Per the plan (N4), candidates are not witnesses, so these
  differences are UNRESOLVED.
- **Before d1c9fd00f, O1 Docling covered only pages 1–5 (6 chunks, 1,385 tokens).** The
  recordings reproduced this, so the sidecar itself returned it: not an applier defect. 33 of 38
  pages were lost silently and the run still reached COMPLETED.
  - Root cause: the sidecar's `RLIMIT_AS` (16 GiB, `canonical_bootstrap.isolate`). Docling's
    native preprocess fails with `std::bad_alloc`, and Docling returns `PARTIAL_SUCCESS` holding
    pages 1–5 (27 `bad_alloc` errors, 6 "pipeline terminated early").
  - The vendored fork never reads the conversion status (`docling_parser.py:1489`/`:1499`), so
    the partial document is chunked as if complete.
  - With the limit not set, the same canonical path returns SUCCESS, 0 errors, all 38 pages and
    44 chunks, within the container's 12 GiB cgroup limit. Raising the limit to 64 GiB was still
    partial; address-space limits truncate native code that reserves virtual memory.
  - The 12-page Docling runs were lossy too: the first range returned PARTIAL_SUCCESS with
    `bad_alloc`, and the 23-chunk run against 44 unconstrained was never full coverage.
  - The pre-fix O1 Docling parity row (0.179) followed from this loss.
  - Also a fork defect: production has no address-space limit, but ignoring the Docling status
    silently truncates under any memory pressure. Added to the fork-defects list; not fixed in
    `vendor/`.
  - **Fixed in d1c9fd00f (L22):** the limit is removed, and a boundary guard turns a non-SUCCESS
    conversion into a failed range (`docling_partial`). The sidecar raises its own
    `oom_score_adj` to 1000, so an OOM kill in the shared container cgroup takes a sidecar,
    not the Go ingestor. Between two sidecars the kernel picks the one using more memory.
  - Live proof: rerun-with-delete of O1 Docling COMPLETED with 44 chunks in one range over pages
    1–38; O2 Docling COMPLETED with 58 chunks (22, 17 and 19 over its three ranges). Both are
    SELF-CONSISTENT with the final tools (`d6_evidence/docling-fixed-final-check.md`).

Parity verdict for both oracles: **INCOMPLETE**. No lab defect is shown, but differences remain
UNRESOLVED (no production revision, DeepDOC variance, refused stages). This is not a parity pass.
Scenario 1 (3 pages, Docling) was re-run after d1c9fd00f: COMPLETED through the guard with the
same 1 chunk and 24 tokens, bucket fully accounted (`d6_evidence/s1-fixed-audit.txt`).

## Open items

1. Closed: the silent Docling page loss. Fixed in d1c9fd00f; O1 and O2 Docling re-ingested with
   full coverage and are SELF-CONSISTENT.
2. DeepDOC run-to-run variance: source shown on O1: global-RNG draws, which on the vendored path are
   the F-D6-2 sites; shares not separated (§7 of `d6_evidence/deepdoc-variance-experiments.md`). The sidecar carries no seed, so the DeepDOC
   self-consistency rows stay UNRESOLVED until the fork fixes F-D6-2 and the vendored copy is
   refreshed; then re-record O1 and O2.
3. Production revision recovered (2026-10-07, `d6_evidence/prod-index-revision.md`): O2
   `b086aeef2`; O1 the pre-fork tree between `4765ff4ee` and `8fc028180` (upstream `d0465ba90`
   parse path, Docling 2.71.0). Drift witnesses can now be built against these revisions; none is built yet.
4. Closed: plan v3.1 asked for an `integration`-tagged 7a; it is an untagged unit test
   (AGENTS.md). The operator accepted the deviation (2026-10-07).
