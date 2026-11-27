# RC-158, RC-171, RC-172: reads under the row lock (lab, 2026-11-27)

Register RC-158, RC-171, RC-172 (new RC-277); rebase prompt L83. Branch `lab/tx-group` (worktree
`/home/jo/rf/ragflow_go-txgroup`), merged as `6e38808aa`; deployed 2026-11-27 09:13Z, binary `c441ccdb`.

## Path

- Enumeration of writers and locks (`enumeration.md`, helper, spot-checked by both reviews).
- Design r0 → sol r1 REVISE (all units; F1-F10) → r1 → sol r2 (cap): U1 REVISE (R2-1, R2-2: the r1 locking head read
  deadlocks commits on different folders and closes a cycle with the admin user delete), U2 APPROVE, U3 APPROVE WITH
  CHANGES (R2-4 recorded as an accepted inverse). r2 FINAL takes the fork's two-read shape for U1; **U1's strategy
  changed after the plan-review cap and was not re-reviewed as a plan**; it was checked by its pins, the MySQL pins and
  the astra code pass.
- Astra code review (`code_review_astra.md`): U1 SHIP WITH FIXES (F1, Low: a batch with an unknown delete ID walked
  other delete IDs' ancestry before its denial; fixed `7c536be61`, pin H8), U2 SHIP, U3 SHIP.

## Units

| Unit | Commit | Change | Pins | Mutants |
|---|---|---|---|---|
| U2 RC-171 | `2fbc62e06` | delete only the mappings read; `deleteFileRow` refuses `ErrFileLinked` | L1-L5, error-code cells | 2 killed (`u2_mutants.txt`) |
| U3 RC-172 | `3f501f2c7` | folder rows by id first; documents `FOR UPDATE` + compare (`ErrDatasetChanged`); `%w`; `CodeConflict` | T1-T4 (clause spy), MySQL late-insert pin | 4 killed + u3b on MySQL (`u3_mutants.txt`) |
| U1 RC-158 | `8db43e7c2`, `7c536be61` | discovery pre-read; strict in-transaction head after the last lock; `ErrCommitFolderChanged`; `max(now, head+1)` | H1-H8, MySQL two-folder pin | 10 killed + u1i on MySQL (1213) (`u1_mutants.txt`) |

Changed expectation: `TestUploadRacingDatasetDeleteDoesNotDeadlockOnMySQL` required both the upload and the delete
to succeed, which orphaned the uploaded document (RC-172 itself); it now requires the upload done and the delete
refused with `ErrDatasetChanged`, rows kept, no deadlock (astra: right).

## Gates

- Unit (`go-lab-test.sh`): service/file, service/dataset, service/document, service, handler, dao/..., admin green
  (`unit_all.txt`; after F1: `f1_unit.txt`).
- MySQL integration (`go-lab-mysql-it.sh`, throwaway databases): file package 10 MySQL pins incl. the new two-folder
  pin and all RC-153 pins (`f1_mysql_it_file.txt`); admin `TestCommitAdmissionDuringUserDeleteOnMySQL` both orders
  (`u1_mysql_it_admin.txt`); document package incl. the late-insert pin, the changed upload race and the link races
  (`u3_mysql_it.txt`). The `deepdoc/native` integration failures in those logs are missing gitignored testdata,
  unrelated.

## Deploy (2026-11-27)

- Build `build.sh --go` from `6e38808aa`, offline builder, root `build-u2adm`, output `bin-txgroup`, sha256
  `c441ccdb00ffd0c8`, Ubuntu LLD 20.1.8; `--api`, `--ingestor`, `--admin --help` print usage (`deploy/`).
- Preflight 09:13:00Z: 0 active `ingestion_task` rows; `task` rows below 1 are the 31 `artifact_enrichment` and 3
  `visual_graph_due` (by design).
- api, ingestor, admin stopped 09:13:17Z; binary `475d3e53` backed up as
  `ragflow-go-lab/backups/ragflow_server.pre-txgroup-20261127T091309`; new binary written and renamed into
  `build/bin`; the three recreated (`--no-deps --pull never --force-recreate`), started 09:13:21Z; `c441ccdb` in all
  three, 0 restarts (`deploy/containers.txt`).
- Live smoke (`deploy/smoke_txgroup.py`, `deploy/smoke/`): 18/18 PASS: retrieval 3/3 (Psychology, music, TCM, 30
  chunks each); two commits on a throwaway folder chain (parent = first, `create_time` increasing, tree keeps the
  file); a file linked to a throwaway dataset deletes with its document; the throwaway dataset deletes; the folder
  deletes.
- Logs since the restart (`deploy/logs_*.txt`): api 86, ingestor 53, admin 40 lines; 0 `byte drift|traceback|panic`,
  0 error lines.
- Rollback: stop the three, restore the backup into `build/bin` (write and rename), revert the merge, recreate them.

## After the deploy (advisor check)

- Wiring pins added (test-only; no redeploy): the commit handler answers `ErrCommitFolderChanged` with `CodeConflict`
  (`TestCommitAuthz_H2_SentinelResponses` cell), and `DeleteDatasets` returns `CodeConflict` for `ErrDatasetChanged`
  (asserted in `TestUploadRacingDatasetDeleteDoesNotDeadlockOnMySQL`); each mutant killed (`wiring_pins.txt`).
- The U1 mutants in the table first ran on the pre-F1 source; re-run on the final tree with H8, all 10 killed
  (`u1_mutants_final.txt`).

## Residuals

- **A refused dataset delete leaves the dataset hollowed.** `ErrDatasetChanged` is decided in the row transaction,
  after the pre-transaction purge, object removal, `RemoveBucket` (which lists and removes every object of the bucket,
  the late document's included), engine delete (snapshot documents only) and vision drop. The dataset then stays
  listed with its snapshot content gone and the late document's row without its object (its chunks stay). Before the
  fix the same window orphaned the late document under a deleted dataset; now any upload or sync in the cleanup window
  reaches this state, not only a row-transaction error. A repeat delete finishes it. Recorded in RC-172's entry.
- Accepted lock-order inverse new with U3: the admin user delete (sol r2 R2-4); RC-148's rename residual; U1's
  strategy changed after the plan cap (no plan re-review).

## Not verified live

The race windows themselves (late link, late document, concurrent commits) are covered by the seam pins and the MySQL
pins, not by a live race.
