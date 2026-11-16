# RC-153 design review r1
Reviewer: codex gpt-6.1-sol (profile: default), plus in-model verification and three additions.
Design: docs/develop/audits/rc153_commit_authz_20261116/design.md (uncommitted, md5 307ba70f0e7608124659d35836525bf2, unchanged during review).
Raw Codex output: /tmp/claude-1000/-home-jo-rf-ragflow-go/14ccc3de-b7f1-4ea2-bcd9-5b05134ada93/scratchpad/codex_rc153_r1.out

## Impact checked
CodeGraph (Codex, CLI): authorizeCommitFiles <- CreateCommit:173 only; ensureFilesInFolder <- authorizeCommitFiles:406;
CreateCommit <- handler interface -> handler/file_commit.go:195 (3 POST routes router.go:485,498,512) + 10 service tests;
folderAccessible <- CreateCommit:183 + 7 readers; NewLockingDatabaseChecker <- dataset/update.go:201,221,636;
lockedCommitFiles <- :372, :456; commitFileInFolder <- :475; respondPermissionErrorIf 54 callers (commit :206).
Own grep for literals: `CreateCommit(` / `authorizeCommitFiles(` outside tests -> only the above. Confirms §4.

1. UNIT §2.2 item 2 (fork delete) | VERDICT High | REASON fork delete writes the live File row (soft-delete status=0), so the stated fork invariant ("delete-only id only needs to be in previous tree state", predicate only for non-delete ids) lets a folder holder soft-delete a File it cannot access once that File moved elsewhere; §2.2 carries over the lab assumption "delete writes no File row", which is false in the fork | EVIDENCE ragflow_p1 api/db/services/file_commit_service.py:376-377; design.md:77-82, :147 | SCOPE §2.2 item 2: require predicate + ancestry for an existing row a delete changes, or redesign fork delete as history-only (then a decision). VERIFIED.
2. UNIT §5 P16 | VERDICT Medium | REASON if the target is absent from FM's previous tree state, the "touch classified as delete-only" mutant is denied by the existing history check with the same sentinel, so P16 cannot kill it | EVIDENCE file_commit.go:382-403; design.md:309 | SCOPE P16 fixture: seed target in FM's tree state, M has no access to the live row. VERIFIED.
3. UNIT §5 P2 | VERDICT Medium | REASON no positive control: a fixture whose delete-only id is missing from R's tree state (or still live -> ErrDeleteLiveFile) passes P2 with G1 misplaced; P0 controls only row-writing pins | EVIDENCE file_commit.go:395-403, :274-281; design.md:293,295 | SCOPE add control O, R, same id (gone from live tree, in tree state) -> accepted. VERIFIED.
4. UNIT §5 batch refusal | VERDICT Medium | REASON every refusal pin is single-target, so a mutant that moves G2-G5 into the per-change loop passes all pins while leaving an object Put from an earlier valid add/modify | EVIDENCE file_commit.go:198-213 (Put inside loop); design.md:284, :293-319 | SCOPE add a pin: valid add first, refused target second -> denial, zero Puts, no rows. VERIFIED.
5. UNIT §5 H1/H3 mutant claims | VERDICT Low | REASON H1 still returns 404 via G1 if the prefilter is bypassed; H3's "Read->Create" mutant survives because M holds Create on R | EVIDENCE database_source.go:1262 (root TenantOperations Read, Create); design.md:315, :317 | SCOPE correct the mutant column (H3 kills Update only; H1 needs a service-not-invoked assertion on a mock to pin the prefilter). VERIFIED.
6. UNIT §3.4 InnoDB note | VERDICT Low | REASON G1 runs before lockedCommitFiles, so the non-locking checker's first read fixes the REPEATABLE READ snapshot before target/ancestor locks; G3 then reads target rows from an older snapshot, contradicting design.md:189-191 (practical impact small: move does not change created_by/tenant_id) | EVIDENCE file_commit.go:352-372; database_source.go:830-833 (plain read when lockRows=false) | SCOPE run G1 after ensureFilesInFolder (same sentinel), or correct the note. VERIFIED (code); snapshot semantics INFERRED.
7. UNIT §3.5 G6 | VERDICT Low | REASON the in-commit duplicate rule must key on distinct file ids; the operations map permits one id renamed twice, which as worded is refused against itself | EVIDENCE file_commit.go:362-370; design.md:201-202 | SCOPE G6 wording / U3. SUSPECTED (depends on implementation).

## Verified clean
- Error mapping §3.6: ErrUnauthenticated -> CodeUnauthorized, ErrPermissionDenied/NotFound hidden -> CodeNotFound (permission/response/errors.go:37-66, handler/common.go:42-48); ErrInvalidPermission is not a permission error -> 500. New sentinels need the errors.Is list at handler/file_commit.go:200 as stated.
- G0: setAuthIdentity sets gin user and permission.WithIdentity from one identity (handler/auth.go:222-227).
- Checker choice: NewDatabaseChecker(tx) plain reads take no row locks; locking variant locks file2document/document/kb/user_tenant (database_source.go:42-53, 826-930).
- Kind mismatch (Folder ref on a file row or vice versa) is skipped -> denied (database_source.go:367-372): P9 "ref kind fixed to File" mutant is killed.
- Policy: root = Tenant visibility, members Read+Create (:1253-1264); non-root private to CreatedBy else tenant owner (:1245-1276); owner short-circuit policy.go:590-592. Fixture claims (M owns fm; O has no access to M's File; S's share does not reach FO; KD created by tenant id dao/file.go:628) hold.
- §4 reach: CreateCommit is the only writer reaching authorizeCommitFiles.
- §2.2 items 1, 3: check_team_permission.py:41-59 and file_commit_api.py:64-85, :99-111 match the description.

## Verdict: ACCEPT WITH FIXES
