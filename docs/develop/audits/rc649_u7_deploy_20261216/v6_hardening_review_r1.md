# RC-649 U7 V6 hardening (F5, F6, F8, F10): review r1

Reviewer: codex gpt-6.1-terra, reasoning high (profile: default), verified and corrected by the codex-code-reviewer agent.
Scope: `git diff -- docs/develop/audits/rc649_u7_deploy_20261216/` (v6_lib.sh, v6_at.sh, v6_ad.sh, v6_af.sh, results.md).
Read-only: no scripts, docker, DB or curl were run. Codex left the tree unchanged (`git status --short` identical before and after).

## Impact checked

No Go code changed; CodeGraph impact is not applicable. Shell helpers, callers found by reading the four files:

- `code0` (v6_lib.sh:13): v6_at.sh:35 (per toggle, inside the loop after `set -- $q`), v6_ad.sh:26 (new-parse branch only), v6_ad.sh:42 (delete), v6_af.sh:27 (re-parse). It is a function, so its `$1`/`$2` are its own; the caller's `$1..$3` from `set -- $q` are restored on return (no clobbering at v6_at.sh:36,40).
- `nbefore` (v6_lib.sh:15): v6_at.sh:41, v6_ad.sh:46. Bound `c` is set by `lt()` (`date -u '+%F %T.%3N'`, v6_at.sh:10, v6_ad.sh:10), the same 23-char fixed-width format as `cut -c1-23` of kclines lines, so `[[ > ]]` lexicographic comparison orders correctly. No matches → prints 0. Empty bound → every line is "later" → 0 (fails closed).
- `EVD` (v6_lib.sh:5): every V6 script derives `P`/`R` from it at source time. Default is the recorded `u7deploy-evidence/v6`.
- `win_<s>.txt` format change (3 → 4 fields): writer v6_at.sh:25, sole reader v6_at.sh:34 in the same run; `q` is the last `read` variable, so its spaces survive.
- Old label `completion-in-transaction`: no remaining reference outside v6_review_r1.md and the recorded v6/af/result.txt.

## Findings

| UNIT | VERDICT | REASON | EVIDENCE | SCOPE |
|---|---|---|---|---|
| 1 results.md live counts | FAIL (Medium, VERIFIED) | The paragraph states "A-D 12/12, A-F 11/11"; the live result files hold 11 and 10 claims. Arithmetic agrees with the files: A-D 9 + parse + delete code0 = 11; A-F 8 + re-parse code0 + task-completed = 10; A-T 13 + 2 = 15 is correct. Codex reported the counts as matching; that is wrong. | results.md:91-92 (the "Live stub runs" sentence); `grep -ac '^CLAIM .*: PASS'` on v6_hardening_20261216/{at,ad,af}/result.txt → 15, 11, 10 (0 FAIL each) | results.md: change to "A-D 11/11, A-F 10/10". |
| 2 Default EVD writes into recorded evidence | FINDING (Low, VERIFIED, pre-existing) | Running any V6 script without `EVD` writes into the recorded `v6/<name>/` (kclines.txt, resp/win files replaced, result.txt appended). New in this diff: A-D's `rm -f snap_after.json` deletes the recorded `v6/ad/snap_after.json` (cited by results.md as the F1 MAP-row evidence) even when the following take fails. The comment at v6_lib.sh:4 is the only guard. Codex rated this Medium; downgraded because the hazard predates the diff and needs an operator mistake. | v6_lib.sh:4-5; v6_ad.sh:54 (`rm -f "$P/snap_after.json"`); results.md:38 cites `v6/ad/snap_after.json` | Optional: v6_lib.sh refuse when `$R` already exists (or make the default a dated fresh directory). Not required for F8. |
| 3 F5 closure | PASS | Both fallbacks now count only claim lines at or before `c`, taken after the after-return SELECT; `claimed-and-acked` keeps the whole-run count. The deviation from r1's suggested bound `b` is justified in results.md (a claim+ack between return and SELECT shows queued=0 and would false-FAIL with `b`); a publish after the return is caught separately by `publish-…-inside-request`. Note: the live run never used the fallback (queued=1 both toggles and the delete), so the bound is proven only by the lead's mutant replay. | v6_at.sh:24-25,41-43; v6_ad.sh:39,46-48; v6_hardening_20261216/at/win_*.txt (`0 0 1`, `1 0 1`) | none |
| 4 F6 closure | PASS | `L=no-completion-order-violation-at-200ms` is used in the PASS, INCONCLUSIVE and FAIL branches; header comment moves the one-transaction property to the pins. | v6_af.sh:4-8,61-62 | none |
| 5 F8 closure | PASS | Stale file removed before the take; failed take → FAIL claim; failed JSON parse → empty `only` → `${1:-}` guards keep `set -u` from aborting and the claim FAILs. | v6_ad.sh:53-59 | none |
| 6 F10 closure | PASS | `code0` FAILs on missing file, non-JSON (`jq` error → empty → `code=none`), `null` and non-zero codes. A-F `task-completed` takes the last word of `id status`; empty row → FAIL. A-D parse claim is absent in the D6 reuse branch (no parse in that run), which is correct. | v6_lib.sh:13; v6_af.sh:36-38; v6_ad.sh:16-27 | none |
| 7 Bash defects (Q2) | PASS | No `set -u` abort (all new optional expansions guarded or always set), no positional clobbering (function scope), time comparisons are fixed-width same-format strings, `set -- $only`/`$q` splitting is intended (numeric fields). | as in Impact checked | none |

## Verdict

SHIP WITH FIXES: fix the two counts in results.md (unit 1). Unit 2 is optional and pre-existing.
