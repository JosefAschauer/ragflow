Reviewer: codex gpt-6.1-sol (profile: default)
(Every Codex finding was checked against the code in-model. Rows tagged [own] came from that check.)

# Review of Q1-e2a fix round 1 (uncommitted, spike/go-qdrant-rc1 @ 4e5919108)
Scope: the delta between the round-1 review state (q1e2a.patch) and the current tree. The delta is saved in
q1e2a_fix1_delta.patch, built from the reconstructed pre-fix tree at prefix_tree_r1/.
Codex raw output: codex_q1e2a_fix1.out (exit 0, verdict SHIP WITH FIXES). Codex left the tree untouched
(git status unchanged).

## (1) Status of #1-#15
| # | Status | Evidence |
|---|---|---|
| 1 | PARTIAL | q1e_prod_ro.sh:33 refuses backslashes. :37 refuses literal `into outfile`/`into dumpfile`, and the client now runs with --skip-system-command. Remaining gap: a comment between the keywords passes the guard (finding A). |
| 2 | Resolved | q1e_lab_window.py DUMP_SH (MYSQL_PWD), used at :355. |
| 3 | Resolved | q1e_lab_window.py:236-259. I checked the ABSENT regex against the host daemon (Docker 29.1.3): "Error response from daemon: No such container: X" and "... network X not found", both rc=1. |
| 4 | Resolved | q1e_driver.py p1_acceptance: P1 fails on a non-2xx store entry or a non-2xx end(k) occurrence, per the main-session ruling. The smoke shares the same helper. |
| 5 | PARTIAL | q1e_l14_window_probes.sh:72-73 (empty discovery) and :114/:153 (required addresses) are fixed. A non-empty partial gateway list still passes (finding B). |
| 6 | Resolved | probes script :35-41 (one STANDIN name, EXIT trap, TERM/INT traps); PROBES_TIMEOUT; L8 checks for stand-ins before and after the down probes (:962-972). |
| 7 | PARTIAL | q1e_lab_window.py:907 keys the re-stop on done("L7"). Two paths still digest with the ingestor running (finding C). |
| 8 | Resolved | :372-376. The SET now runs in the column-list session. |
| 9 | Resolved | minio_digest with os.walk(onerror=raise). A missing root also raises. |
| 10 | Resolved | q1e_prod_ro.sh:48 `update_time IS NULL OR ...`. |
| 11 | Resolved | precondition :616-617. |
| 12 | Resolved | q1e_driver.py entered_run rejects any L<n> step. |
| 13 | Resolved | :831-839 fsync the archived file, the archive dir and its parent, then remove state.json. |
| 14 | Resolved | go_lab_rebase_prompt.md:446-449. |
| 15 | Resolved | test_q1e_driver.py RealServers binds port 0 and reads the ports back. |

## (2) Defects remaining or introduced
| # | Sev | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| A | Medium (same class as #1; no in-tree caller) | vision_sidecar/harness/q1e_prod_ro.sh:37 | A comment between the keywords defeats the substring refusals. These all passed check() and reached the mysql exec, run here against a stub docker on PATH: `select 1 into/**/outfile '/tmp/x'`, `select 1 into/*!*/outfile '/tmp/x'`, `select * from task for/**/update`, and `into -- c<newline>outfile`. MySQL treats a comment as token whitespace, so the server would run INTO OUTFILE, and SET SESSION TRANSACTION READ ONLY does not block file writes. secure_file_priv limits where the file can go. | Refuse comment syntax outright in check(): `/*`, `#`, `-- `. Every in-tree statement (ROW98_SQL, the cmd_cases dialog query, idle) contains none of them. Add the four strings above to test_non_read_statements_are_refused_before_any_docker_call. | Guard admission VERIFIED (stub). Server-side execution SUSPECTED (production is off-limits, not run). |
| B | Low | vision_sidecar/harness/q1e_l14_window_probes.sh:67 (also :65) | The exit statuses of the discovery pipelines are discarded. When the multi-network `docker network inspect ... $(docker network ls -q)` fails for one network after printing the others, GATEWAYS is non-empty, the new check at :73 passes, and that gateway's published ports are never probed. Codex reproduced this with a shell stub (partial stdout, rc 1 -> discovery rc 0). | Capture the outputs into variables, check the rc of `network ls` and of each `network inspect` (or inspect per network), and fail with `result=FAIL (discovery)`. Add a test for partial output with a non-zero rc. | VERIFIED (code). Realistic trigger is narrow: a network removed or a daemon hiccup between ls and inspect. |
| C | Low | vision_sidecar/harness/q1e_lab_window.py:907 | The re-stop condition is done("L7"), and that marker is lost or never set in two cases. (i) [Codex] A retry clears done on L7-L9 and saves (:908-912), then dies before the stop at :915. The next leave sees done("L7") False and digests with the ingestor running. (ii) [own] The earlier leave's L7 started the ingestor but then failed, for example the post-start inspect at :937 now raises StepFailed on a docker timeout (new under #3). Leave stops at L7, so done("L7") is False on the retry, and L6 digests with the ingestor running. Both cases fail loudly (D differs, state.json kept), but they reopen the #7 stuck-leave class. | Key on `self.started("L7")`, which survives the clearing and is set by any L7 attempt, or simply stop the ingestor in every L6 attempt when ingestor_stop was done and it is running. Pin with a test that fails right after the clearing save, and one where L7 fails after start. | VERIFIED (code paths read: leave loop :802-823, begin_step/finish_step, l7_ingestor :933-940). |

Checked and clean:
- **Guard refusals vs legitimate statements.** ROW98_SQL, the cmd_cases dialog statement and the idle statement contain no backslash, ';', locking clause or INTO OUTFILE. ProdRoGuardTests runs both statements through the real script. --skip-system-command on the 8.4.5 client is shown in q1e2a/fix1_mysql_client.log; I did not re-probe production.
- **Tri-state inspect.** All leave callers are inside the leave loop's `except Exception`, so a docker error fails the step loudly. Two callers raise a traceback instead: enter() :535, before state.json exists, and status(). Nothing has changed at that point (the report states this). L4's "already gone = done" still holds, because absence is exactly rc 1 plus the daemon's message.
- **L6 retry on the normal path.** Clearing L7-L9 before the stop and the quiescence check is correct: L7 reruns on every outcome, which W30 pins. A second stop of an ingestor mid-task fails quiescence loudly; the enter step behaves the same way.
- **EXIT/TERM traps.** $T is expanded when the trap runs (set at :26). An explicit `exit "$fail"` keeps its status through the EXIT trap. The inner `timeout 900` runs in its own process group, so the outer TERM waits for the running probe (at most 900 s) and then runs `exit 143` and the EXIT trap. Python's sh() SIGKILLs only the outer `timeout` after +30 s; the orphaned bash still runs the trap. The behaviour is as the report describes.
- **p1_acceptance.** read_answers reads out/<case>/end.<server>.json, the same path Phase writes at q1e_driver.py:381. An aborted phase already makes result.ok false.
- **L10 fsync.** Order: copy, fsync the file, move the journal, fsync the archive dir, fsync runs/, unlink state.json, fsync the state dir. Correct.

## (3) Do the new mutants pin what they claim?
- **Kill counts.** Re-run here: `python3 -B harness/q1e2_mutation_check.py` gives 62 mutants, all killed, live tree unchanged (log: mutation_fix1_review.log). Anchor uniqueness is asserted in the checker (:335). Codex confirmed that each of the 25 new anchors occurs exactly once.
- **Read check of each mutant against its named test.** All pin their stated behaviour:
  - D21/D22 each remove one non-2xx source.
  - W18/W19/W31 turn an error into absence.
  - W22/W30 test the re-stop and the clear-before-quiescence order.
  - W28 is killed by the missing-root part, even as root.
  - S4 removes the EXIT trap. The test also asserts that no `exit=` follows the stand-in, so the rm must come from the trap.
- **Coverage limits** (no defect; noted for honesty):
  - W22/W30 do not cover finding C.
  - P2 does not cover comment-split keywords (finding A).
  - S1/S2 cover empty results only, not partial ones (finding B).
  - W29 pins only fsync_dir(archive). The archived file's os.fsync (:832-833) and fsync_dir(runs/) are unpinned; deleting them fails no test.
  - S4 is timing-based (a 2 s kill inside a 4 s stub sleep).
  - The dialog statement in ProdRoGuardTests is a copy of the one in cmd_cases.

## Tests touched
- Host: `cd vision_sidecar && python3 -B -m unittest test_q1e_servers test_q1e_driver test_q1e_window`: Ran 114 tests in 90.7 s, OK (re-run here).
- Mutation check: 62/62 killed, live tree unchanged (re-run here).
- No window, container or production operation was run. The only docker commands were two read-only inspects of non-existent names, to check the ABSENT messages.

## Verdict
SHIP WITH FIXES. Twelve findings are resolved. #1, #5 and #7 are partial (A, B, C). None lets the in-tree path write to production or leave the lab silently changed:
- A is a contract gap in the guard with no caller.
- B and C are narrow, loud recovery-path gaps.

Fix A and C before the next real P1; each is a one-line change plus a test. Fixing B is cheap and recommended.
