# Stage-1 comparison: S2 record (2026-12-10)

S2 of `design_stage1.md` r2 is complete on all three datasets, and every scan and server gate passes. The run was
read-only on qdrant-go: scroll, query and count only. It did not call the encoder or `/retrieval`, and the transport
refused no request. The verdicts (decision rule, depth equivalents, D1 normalisation) belong to S3; this record
holds the run facts and raw means only.

## Code and review

- **Code:** `stage1cmp.py`, with two new subcommands:
  - `scan2`: a full scan that scores R32, E24 and G32 on the client and writes the checkpoint;
  - `server`: reads the checkpoint and runs P, the E24 and G32 stage 2, the D rungs and D@P.

  Commits:
  - `30a48c5ed2`: the S2 code;
  - `1bc0c1ab6d`: the review fixes.
- **Review:** codex-code-reviewer, sol, `review_s2_stage1cmp_sol.md`, ACCEPT WITH FIXES. The lead checked F1-F5
  against the code and folded all five in:
  - **F1:** D survival is read on the server's own stage-1 set at k. G3 only bounds client against server at 128.
    The client-rank survival is kept beside it as `survival_client_rank`.
  - **F2:** stale outputs are removed at the start of each phase.
  - **F3:** the D128 gate covers every question, and a new gate fails when a candidate fails on every question.
  - **F4:** D@P runs even when P's stage 2 fails.
  - **F5:** the server phase requires the S1 preflight gates to have passed.
- **Not reviewed:** the fix commit `1bc0c1ab6d` had no second review round. The failing branches of the F3 gates
  were never exercised. The results do not depend on them: every server run shows n equal to the question count and
  `failed_calls {}`.
- **Selftest:** 41 checks on the host. Each of six mutants of the new helpers fails at least one check (killed):
  `top_ranked`, `rank_of`, `e24_rows`, `p_set`, `band_ids` and `region_share`.
- **Smoke:** a pre-review Psychology scan2 and server run passed. Its output was replaced by the counted run below.

## Design points settled in code (advisor, before writing)

- **Exact (c) ranks, not just the heap.** For every (c) top-20 point, the checkpoint stores its exact rank and score
  under R32, E24 and G32. TCM's P set (555 to 2,885 points, median 1,749) can pass the top-2048 heap, so
  survival at any k reads these ranks. The heap serves the stage-1 id sets, the band at 128, the region share and
  tokens per row.
- **Client scoring only of points that pass the re-check** matches live only if the re-check drops nothing. The
  gate `dropped_recheck_zero` holds on all three datasets.
- **E24's row count:** `e24_rows(n) = min(32, ceil(n/24))`. The scan asserts that the re-pooled rows equal the
  stored rows wherever E24 gives 32 rows (gate `e24_identity_at_32_rows`).
- **S1 evidence is untouched:** `scan2` uses its own phase name (`s2scan`) and never writes
  `s1cmp_preflight.json`.

## Runs (batch 70, one container call per phase; `res/s1cmp_exit.jsonl`, `res/s1cmp_s2_*.out`)

| dataset | scan2 | peak RSS | server | exit |
|---|---|---|---|---|
| Psychology | 77 s, 3,121 points | 2.23 GB | 37 s | 0, 0 |
| music | 78 s, 4,085 points | 2.22 GB | 46 s | 0, 0 |
| TCM | 2,032 s (34 min; the projection was 32), 267,650 points | 2.71 GB | 316 s | 0, 0 |

- The counted runs (from 20:16Z) used the reviewed and fixed script: `stage1cmp.py` is byte-identical to
  `1bc0c1ab6d`, which was committed after the runs. The 20:12Z Psychology lines are the pre-review smoke.
- The base RSS after the vendored import is 1.39 GB.
- Every peak is above the 2 GB target and well under the 6 GB cap; the target is not a failure (handover 10r).
- No OOM kill and no timeout. TCM's timeouts were 3 h for the scan and 2 h for the server phase.

## Gates

| Gate | Psychology | music | TCM |
|---|---|---|---|
| `points_count` before and after the scan and the server phase (A1 constants) | 3,165 | 4,103 | 272,075 |
| Scope counts sum to `points_count` (page / region / group / empty) | 1,470 / 1,695 / 0 / 0 | 1,192 / 2,911 / 0 / 0 | 16,267 / 254,206 / 1,602 / 0 |
| `scan_complete` (streamed = filtered) | 3,121 | 4,085 | 267,650 |
| G2: maximum absolute difference against the stored rows | 0.0 | 0.0 | 0.0 |
| G5: no toolkit WARNING | ok | ok | ok |
| G3: client top 128 = server top 128 for every question; maximum score difference on common ids; no band fetch past 256 | ok, 3.4e-6 | ok, 3.2e-5 | ok, 4.9e-6 |
| The re-check dropped no point | ok | ok | ok |
| E24 equals the stored rows at 32 rows | ok | ok | ok |
| Every (c) point scanned | ok | ok | ok |
| D128 reproduces M2's (b) under G4's rule | 20/20 | 33/33 | 30/30 |
| Failed server calls | 0 | 0 | 0 |
| Refused requests | 0 | 0 | 0 |

- G3 on Psychology and TCM is new in S2, as the design requires.
- **Cross-checks** (re-run on the counted output after F1):
  - **Survival:** D128 survival equals M2's `s1_ids` survival on every question of every dataset (0 mismatches),
    which is U0's table:
    - TCM 0.225 = 135/600;
    - music 0.248 = 164/660;
    - Psychology 0.762 = 305/400.
  - **Fidelity (known answer):** mean D128 `fidelity20` equals M2's `fidelity20_b_vs_c` (`res/summary.json`) to 4
    places: TCM 0.3289, music 0.3068, Psychology 0.8076.
  - **F1:** survival on the server stage-1 set equals `survival_client_rank` on every question at every D rung and
    D@P (0 differences on all three datasets).
- **G5:** no point has a single stored row (`g5_single_row_points` 0 on all three datasets).

## Token recount under the live filter (carried from S1)

| dataset | scope | points | median tokens | unpooled (≤ 32) |
|---|---|---|---|---|
| TCM | page | 14,488 | 747 | 34 |
| TCM | region | 253,162 | 74 | 45,329 |
| music | page | 1,184 | 746 | 0 |
| music | region | 2,901 | 176 | 428 |
| Psychology | page | 1,449 | 725 | 5 |
| Psychology | region | 1,672 | 210 | 109 |

## Raw means (descriptive; S3 applies the decision rule with paired counts)

These are mean per-question total survival of (c)'s top-20 and mean Fidelity@20. Set size is the median.

| candidate | TCM surv / fid | music surv / fid | Psychology surv / fid | set size (TCM / music / Psy) |
|---|---|---|---|---|
| R32 = D128 | 0.225 / 0.329 | 0.248 / 0.307 | 0.762 / 0.808 | 128 |
| E24 | 0.467 / 0.522 | 0.811 / 0.811 | 0.895 / 0.907 | 128 |
| G32 | 0.212 / 0.310 | 0.232 / 0.292 | 0.740 / 0.784 | 128 |
| D256 | 0.262 / 0.359 | 0.348 / 0.405 | 0.897 / 0.928 | 256 |
| D512 | 0.302 / 0.385 | 0.530 / 0.584 | 0.963 / 0.975 | 512 |
| D1024 | 0.350 / 0.438 | 0.821 / 0.833 | 0.997 / 1.000 | 1024 |
| D2048 | 0.400 / 0.482 | 0.986 / 0.986 | 1.000 / 1.000 | 2048 |
| P | 0.668 / 0.637 | 0.815 / 0.801 | 0.922 / 0.904 | 1,749 / 447 / 256 |
| D@P | 0.393 / 0.483 | 0.492 / 0.545 | 0.895 / 0.924 | as P |

- No verdict is drawn here.
- The per-scope survival (the cost to regions under E24), the paired improved/worse counts, the depth equivalents
  and the D1 normalisation are S3's.
- **Survival sources:**
  - the D rows use the server's stage-1 set (F1);
  - E24 and G32 use the client rank ≤ 128;
  - P uses membership in its Qdrant id set.
- **R32 is the `D128` key:** the jsonl has no `R32` key.
- **Unavailable:** tokens per row of P's stage-1 points. The checkpoint `meta` covers only heap and (c) ids. This is
  not worth a rescan.

## Outputs

- `res/s1cmp_<dataset>_scan.json`, the checkpoint: heaps, bands at 128, (c) ranks, metadata, page index, and the scan
  gates under `scan`. TCM's is 31.8 MB.
- `res/s1cmp_<dataset>.jsonl`: one row per question, with every candidate's 20 points, survival by scope, fidelity,
  region shares, set size and timings.
- `res/s1cmp_<dataset>_server.json`: the server gates.
- `res/s1cmp_<dataset>_status.jsonl`: the phase markers.
