# RC-277 review (in progress, own pass while codex astra runs)
Scope: git -C /home/jo/rf/ragflow_go-rc277 diff 1762db17b..682d9b2f3
F1 (Medium, candidate): a "2" space is invisible to ListSpaces (permission/database_source.go:741 active-only scope; dao GetByIDs active-only) and CreateSpace refuses same name while "2" (skill_space.go:231). Transient double failure previously converged via "0" + same-name create purge (skill_space.go:238, 255-275); now needs a DELETE by an id the UI no longer shows.
F2 (Low, pre-existing): panic recover marks "0" (skill_space.go:566-572) - contradicts new invariant.
F3 (Low, pre-existing): concurrent re-drives: loser's step 3 DeletePermanentByName hard-deletes the winner's fresh "0" row (skill_space.go:637-640, dao/skill_space.go:130). No functional harm.
Seam: no t.Parallel in skill_space tests; background goroutine in redrive tests only reads var before the polled CAS. Acceptable.

## Codex astra result (exit 0, profile default, tree clean): SHIP, no defects. Did not raise F1.
F1 confirmed: GetSpace (392-410) returns "2" by id, but no list path yields the id; web/src has no deleting handling. Transient-then-cleared: old "0" -> same-name create purge (238, 255-275) self-heals; new "2" -> create refuses at 231 forever until DELETE by id. Permanent failure: stuck under both rules (purge refuses create).
Q2: DeleteFiles on a missing id returns "file or Folder not found" (file_delete.go:36) -> loser goroutine stays "2", winner CASes; convergence holds. 
Seam: build.sh --test does not pass -race for unit tier (race only for native integration concurrency tests, build.sh:1064-1094); no t.Parallel in skill_space tests.
Final verdict: SHIP WITH FIXES (F1 Medium narrow fix or recorded gap).
