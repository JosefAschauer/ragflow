# V6 scan F3 fix review r1 (TIER regular)

Reviewer: codex gpt-6.1-terra, reasoning high (profile: default; Codex app 0.178.0), lead-verified with live probes.
Scope: uncommitted `git diff -- v6_lib.sh results.md` (dir docs/develop/audits/rc649_u7_deploy_20261216).

## Impact checked
- `scan` (v6_lib.sh:49-56): callers v6_at.sh:51, v6_ad.sh:62, v6_af.sh:66, each
  `scan "$T0" && claim ok log-scan || claim no log-scan`, after `stub_end`, right before the VERDICT line.
  T0 from `now` (v6_lib.sh:10). CodeGraph does not index shell; read directly (Codex and reviewer).
- Uses `log` (v6_lib.sh:11, tee -a $R). `kclines`/`ilog` (v6_lib.sh:31, rc649_acceptance_20261212/lib.sh:13)
  read the api/ingestor docker logs; unchanged. Nothing reads admin logs except `scan`.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | High | v6_lib.sh:53 (with v6_at.sh:51, v6_ad.sh:62) | The 0-line rule applies to admin, which logs only a pair of `/api/v1/admin/reports` lines every 12 s; A-T and A-D windows are 5-9 s, so a clean run false-FAILs `log-scan` when no heartbeat lands in the window. | Fail on rc != 0 for all three; require > 0 lines only for api and ingestor (their knowledge_compile lines are what the run's claimed-and-acked claims already need); for admin accept an rc-0 empty read, or also check it is running. Update the v6_lib.sh:47-48 comment. | VERIFIED |
| 2 | Medium | results.md:98-99 | "Every V6 run window has their knowledge_compile lines, so the change does not affect the runs" is false: the recorded v6/ad window has 0 admin lines, so the new scan would have failed that recorded run; the note also never says why admin is non-empty. | Rewrite after fix 1; state the per-container basis (api/ingestor: knowledge_compile lines; admin: rc only) and cite the window counts below. | VERIFIED |
| 3 | Low | v6_lib.sh:51 | `2>&1` merges docker CLI stderr into the read; an rc-0 read whose only text is a CLI diagnostic would count as > 0 lines and 0 markers. | Optional: read with `2>"$errf"` and fail on non-empty CLI stderr only if the container's log stream is captured separately (`docker logs` sends the container's stderr to its stderr too, so a plain split is not a fix). | SUSPECTED (shell behaviour shown by Codex probe; no Docker rc-0 diagnostic observed) |

Evidence for 1 and 2 (lab, read-only; `docker logs --since T0 --until VERDICT | wc -l`, containers not recreated since 07:32:02Z):

    v6/at                   07:42:13.710..07:42:19.117  api=6  ingestor=54  admin=2
    v6/ad                   07:47:55.564..07:48:00.642  api=5  ingestor=27  admin=0
    v6/af                   07:48:02.897..07:49:49.561  api=7  ingestor=63  admin=18
    v6_hardening/at         14:23:11.118..14:23:16.581  api=6  ingestor=54  admin=2
    v6_hardening/ad         14:23:22.923..14:23:31.434  api=10 ingestor=103 admin=2
    v6_hardening/af         14:23:31.439..14:25:21.103  api=7  ingestor=48  admin=18
    admin cadence (live): 18:32:15.758/.761, 18:32:27.758/.762, 18:32:39.759/.762 ... (pair every 12 s)

## Verified clean
- Q1: `out=$(timeout 30 docker logs ... 2>&1); rc=$?` captures the pipeline-free substitution status
  (locals declared beforehand), incl. timeout 124 and missing container; no -e so the loop continues and `bad=1`
  sticks. `printf '%s' "$out" | grep -ac ''` counts an unterminated last line and gives 0 for empty output;
  the marker grep's rc 1 on no match only affects status, `c` is still `0`. Trailing-newline stripping and
  NUL dropping do not hide a marker line. No vacuous PASS found beyond #3.
- `--since` with the `now` format (ms, Z) is accepted by the daemon (probes above used those exact T0 values).
- api and ingestor are non-empty in every recorded window; a 0-line api/ingestor read co-occurs with an already
  failing claimed-and-acked/publish claim, so failing closed there is correct.
- results.md 92-93: "The line counts above" refers to results.md:41 (`v6/scanfull/result.txt`: 86/277/322); accurate.
- Codex left the tree unchanged (git status: only the pre-existing changes plus this file).

## Tests touched
None (harness helper; no test suite). Not re-run: the V6 batches.

## Verdict
SHIP WITH FIXES
