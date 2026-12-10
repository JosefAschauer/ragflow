# Stage-1 comparison: S1 record (2026-12-10)

S1 of `design_stage1.md` r2 is complete, and every gate passes. The run was read-only on qdrant-go. It did not call
the encoder or `/retrieval`, and the transport refused no request.

## Code and review

- **Code:**
  - `stage1cmp.py` (subcommands `gates`, `scan`, and `selftest` on the host);
  - `run_stage1.sh`, which keeps run_harness.sh's flags and adds `--init` and `timeout -k 30`. It drops the token
    and the egress network. The exit code goes to `res/s1cmp_exit.jsonl`, written on the host side.
- **Review:** codex-code-reviewer, sol, `review_s1_stage1cmp_sol.md`, ACCEPT WITH FIXES.
  - F1-F9 were folded in `0a5870c031`.
  - F1, a real defect: G4's tolerance blocks admitted a member change at a near tie (lead-tcm-06 at ranks 19/20).
    G4 blocks now use exact scores, and only one member may differ, in the rank-20 block.
- **Selftest:** 29 checks. Every comparator passes its good case and fails its bad case, including F1's near-tie
  and both-replaced cases.

## Amendment A1 (recorded in the design)

The first gates run failed G1 `points_count` on TCM (272,075 against r2's 270,473). The r2 figure is the page +
region sum. A read-only count by scope gave:

| | page | region | group |
|---|---|---|---|
| TCM | 16,267 | 254,206 | 1,602 |

- All 1,602 group points carry `artifact_group_kind`, which the live filter excludes.
- Music and Psychology have no group points.
- Page and region equal M0's counts, `points_count` was stable on every read this session, and G1 and G4
  reproduced M2. So the **filtered population** is unchanged.
- Whether the 1,602 group points predate M2 is not shown, because no earlier group count exists. They lie outside
  every gate's filter.
- The constant was corrected, and the second run passed.
- Probe output (read-only counts by `vision_scope_kwd` and by non-empty `artifact_group_kind`):
  - `TCM {'page': 16267, 'region': 254206, 'group': 1602, 'has_group_kind': 1602}`
  - `Psychology {'page': 1470, 'region': 1695, 'group': 0, 'has_group_kind': 0}`
  - `music {'page': 1192, 'region': 2911, 'group': 0, 'has_group_kind': 0}`

## Gates (`res/s1cmp_preflight.json`)

| Gate | Result |
|---|---|
| G5 | The toolkit is available with no toolkit warning. Direct `_toolkit_gaussian_pool` logged no WARNING on any D1 point or scanned point |
| G1 | All 83 (c) lists equal M2's point for point. The 3 TCM cutoff ties (cap-01, lead-tcm-07, lead-tcm-16) are reproduced as ties. `points_count` was 272,075 / 4,103 / 3,165, unchanged before and after each scan |
| G4 | All 83 (b) lists are reproduced from M2's `s1_ids`, and HasId covers all 128 ids per question. The only allowance used is order inside exact-score blocks, and the block that is reordered varies between runs (server tie order). `rank20_member` occurs 0 times in the preflight file |
| G2 | Max abs diff 0.0 on every music point (4,085) and every TCM pilot point (2,030). No D1 point is above 1e-5; the D1 gate keeps violations only, not a maximum |
| G3 | Music: the client's top 128 equals the server's for all 33 questions. The max score difference on common ids is 3.2e-5, and no band fetch went past 256. In D1, the t ≤ 1 bin has zero gap. Psychology and TCM G3 run in S2 (design) |

Client late MaxSim against M2's server (c) scores, max abs diff: TCM 5.3e-6, Psychology 4.6e-6, music 3.4e-5.

## D1 (descriptive; `res/s1cmp_d1.jsonl`)

Gap = MaxSim(late) − MaxSim(R32), mean per bin. Bins with fewer than 5 points are not read.

| dataset | scope | 1<t≤4 | 4<t≤12 | t>12 |
|---|---|---|---|---|
| TCM | region | 2.47 (204) | 3.78 (98) | (4, unread) |
| TCM | page | — | — | 7.06 (292) |
| music | region | (2, unread) | 3.09 (114) | 7.08 (151) |
| music | page | — | — | 6.23 (392) |
| Psychology | region | 1.98 (6) | 3.73 (169) | 4.08 (7) |
| Psychology | page | — | — | 5.07 (218) |

- The t ≤ 1 bin is 0.000 (TCM, n=2).
- In every readable bin the gap grows with t, among regions and from regions to pages, which is what H predicts.
- **Caveat for S3:** the gap is an absolute MaxSim sum, so it scales with the number of query rows. Bins mix
  questions. S3 should also read the gap per question, or normalised by query rows, before making an H/H0 claim.

## Sizing (`res/s1cmp_preflight.json` `scan_music`, `pilot_TCM`)

- **Music full scan:**
  - 4,085 points, 76 s;
  - base RSS 1.39 GB after the vendored import, peak 2.34 GB at batch 100;
  - the linear model gives 74, so the batch is set to **70** (target ≤ 2 GB).
- **TCM pilot:** 2,030 points at batch 70 in 14.5 s, with peak 1.74 GB.
  - The projected full scan is **1,911 s** (32 min) for 267,650 filtered points, under the 3 h budget.
  - TCM E24 is therefore available, and TCM streams `vision_late`.
- **Tokens:**
  - Music regions: median 176, 428 of 2,901 unpooled.
  - TCM pilot regions: median 74, 334 of 1,925 unpooled.
  - Pages: median about 746 in both.

## Launcher timeout path (verified after the run)

- `HARNESS_TIMEOUT=20 ./run_stage1.sh scan --dataset music --batch 100` exited 124 after 20 s. TERM landed, and
  `-k` did not fire.
- It appended a 124 line to `res/s1cmp_exit.jsonl`. It left a start marker with no end marker in
  `res/s1cmp_music_status.jsonl`; the 20:04:28 entries are this test.
- No `vision-stage1-*` container remained.
- `scan_music` in the preflight file is still the 19:58 run, because the killed worker never merged.
- With `-k`, exit 137 is ambiguous: it is either an OOM kill or the timeout's KILL. Tell them apart by end − start
  against `timeout_s`.
