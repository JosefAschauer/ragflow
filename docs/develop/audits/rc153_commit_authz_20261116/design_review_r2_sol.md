# RC-153 design review r2 (final round)
Reviewer: codex gpt-6.1-sol (profile: default), plus in-model verification and two additions (U9, U10) and one note (U11).
Design: docs/develop/audits/rc153_commit_authz_20261116/design.md rev 2, md5 935bf4bcc29fee05bd8ca176fcb49ffb (same before and after review).
Raw Codex output: /tmp/claude-1000/-home-jo-rf-ragflow-go/14ccc3de-b7f1-4ea2-bcd9-5b05134ada93/scratchpad/codex_rc153_r2.out (exit 0). Tree unchanged (git status: untracked only).
Code drift: git diff e67d57131..HEAD -- internal/ is empty, so the design's line numbers hold.

## Impact checked
- codegraph callers (own run + Codex): authorizeCommitFiles <- CreateCommit file_commit.go:173 only; ensureFilesInFolder <- authorizeCommitFiles:406; lockedCommitFiles <- :372, :456; handler interface fileCommitService.CreateCommit (handler/file_commit.go:35) <- handler CreateCommit :195 (routes per r1).
- Locking reads in the tx before the planned G1: :353 folder, :416 targets, :456 ancestors; no plain read before :406.
- Handler: folderAccessible (dao.DB + real checker) runs before the service call (:183 vs :195); handler fixture has SQLite + WithIdentity (file_commit_test.go:159-199), so H1 "mock not called" is feasible.
- Fork (read): create_commit file_commit_service.py:220-401 has no id pre-check; delete :376-377 File.update(status=0) by id; item saved for every id :397; tree entry only touched if present :380. API file_commit_api.py:103-145 checks only the folder.

## Round-1 findings
1. UNIT r1#1 fork delete | VERDICT RESOLVED (with new gap U8) | REASON delete is now treated as a row write; (a)/(b) are coherent | EVIDENCE design.md:89-99; ragflow_p1 file_commit_service.py:376-377 | SCOPE -
2. UNIT r1#2 P16 | VERDICT RESOLVED | REASON correct code: "touch" scoped -> G1 ok (M owns FM) -> G3 denies; mutant: id in tree state passes :401, loop switch has no "touch" case -> commit accepted -> killed | EVIDENCE design.md:335; file_commit.go:382-403, :204-309 | SCOPE -
3. UNIT r1#3 P2c | VERDICT RESOLVED | REASON O on R: id in tree state, scoped empty, owner short-circuit policy.go:590; fileTreeContains false on a missing row :94-95 -> tombstone | EVIDENCE design.md:320-321 | SCOPE -
4. UNIT r1#4 P22 | VERDICT RESOLVED | REASON valid add first, then a refused target per G2-G5, zero Puts asserted | EVIDENCE design.md:137, :336; file_commit.go:196-213 | SCOPE - (see U9 for G6)
5. UNIT r1#5 H1/H3 | VERDICT RESOLVED | EVIDENCE design.md:342, :344, :367-369; handler/file_commit.go:183-195; database_source.go:1262
6. UNIT r1#6 step order | VERDICT RESOLVED | REASON G1/G3 after ensureFilesInFolder in §3 table, :135-137, §3.4 :209-214, U1. Implementer note: :406 `return ensureFilesInFolder(...)` must be restructured so G1 still runs on delete-only commits (ensure returns nil early :424-426); design.md:124 already requires that | EVIDENCE file_commit.go:351-406
7. UNIT r1#7 G6 identity | VERDICT RESOLVED (wording); pin gap U10 | EVIDENCE design.md:224-227; dao/file.go:468-477

## New in revision 2
8. UNIT §2.2 item 2 option (a) | VERDICT Medium | REASON (a)'s no-row branch grants a tombstone without requiring the id to be in the folder's previous tree state; the fork has no such check (no pre-check in create_commit, item saved for any id), so a folder holder records delete items for arbitrary ids that get_file_version_history then exposes - the reason the lab rule exists (file_commit.go:342-346) | EVIDENCE design.md:94-96; ragflow_p1 file_commit_service.py:367-381, :397, :957-962; file_commit_api.py:103-131 | SCOPE §2.2 (a): add "and the id is in the previous tree state" (+ ErrDeleteLiveFile-equivalent only if (b)). Text introduced by rev 2; the arbitrary-item behaviour itself is pre-existing in the fork. VERIFIED (Codex + own read).
9. UNIT §3 :137 / §5 P22 | VERDICT Medium (pin gap) | REASON G6 is a refusal that must also precede the per-change loop (precedent: normalizeCommitRenames, file_commit.go:105-108, pin TestCreateCommitRejectsInvalidRenameBeforeWritingObjects), but :137 names only G1-G5 and no pin has a valid add before a colliding rename; the natural mutant "NameExists inside case rename (:290-297)" passes P17/P18 and leaves the add's object Put (:212) behind | EVIDENCE design.md:129, :137, :336-338; file_commit.go:204-215, :290-297 | SCOPE :137 -> "G1-G6"; P22 add a G6 variant (add on fo, then rename onto a sibling name). Present since rev 1 (not caught in r1), not a rev-2 regression. VERIFIED.
10. UNIT §5 P17/P18/P20 vs §3.5 final-name rule | VERDICT Low (pin gap) | REASON no pin renames one File twice, so two mutants survive: in-commit duplicate keyed on change entries (one File renamed twice to the same name refused against itself) and sibling query on the first instead of the final name | EVIDENCE design.md:224-227, :337-340 | SCOPE add to P18: one File renamed twice to one name -> accepted; one File renamed first onto a sibling name, then to a free name -> accepted (and reverse order -> refused). Rule text new in rev 2. VERIFIED (pin table read).
11. UNIT §3 order (note) | VERDICT Low, pre-existing | REASON with G1 after the locking reads, a caller who only passes the handler's Read prefilter (any member on the root) takes FOR UPDATE locks on arbitrary target ids and their ancestors, of any tenant (lockedCommitFiles has no tenant filter, :416), until G1 denies; that is today's behaviour, held briefly, and the price of r1#6 | EVIDENCE file_commit.go:372, :411-417, :456 | SCOPE note only, or §3.4 one line; no change required.

No other new defect found in §2.2, §3, §3.4, §3.5, §5.

Remaining risk: U8 (rev-2 text gap; protects against a pre-existing fork behaviour), U9 (gap carried from rev 1), U10 (rev-2 rule without pin). Snapshot/lock claims remain inspection-only (INFERRED). U11 pre-existing.
Verdict: ACCEPT WITH FIXES
