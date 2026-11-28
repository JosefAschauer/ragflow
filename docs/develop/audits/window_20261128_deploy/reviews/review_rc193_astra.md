# RC-193 astra review (998ad6134) — in progress
## Impact checked (codegraph CLI, worktree ragflow_go-rc193)
- commitAncestorsInTenant: 1 caller authorizeCommitTargets:663
- authorizeCommitTargets: 1 caller authorizeCommitFiles:578
- lockFolderAncestry: 1 caller authorizeCommitFiles:530
- authorizeCommitFiles: 1 caller CreateCommit:248 (service); handler CreateCommit:195; routes router.go:485,498 (+ /commits)
- RecordPageEdit (file_commit.go:867) writes commit+item rows only, no File row, does not take FileChange targets.
## Own analysis (pre-codex)
- All rows in `walked`: scoped (lockedCommitFiles FOR UPDATE :492), liveDeletes (same read), ancestors (lockedCommitFiles :795). No new read.
- Placement (:534) runs before G2a; G2a defensive branches (missing/cycle/"") unreachable after placement passes, but deny correctly.
- Writers of File rows (upload :52, CreateFolder :33 check parent tenant) => mixed-tenant tree needs move (RC-194) or legacy data.
- Q3: fork plan says no refusal below skill_space ancestor; G2a ignores source -> consistent. .skills (file_folder.go:236) and skill_space folders (skill_space.go:285-295) are type folder, tenantID of the tenant.
- No findings so far.
## Codex gpt-6-astra (default profile) — exit 0, verdict SHIP, no findings
Output: /tmp/ragflow-go-codex-review-rc193-astra.out. Codex could not run tests (office_oxide missing in sandbox).
Tree after codex: only untracked .codegraph/ and .serena/ (no tracked changes).
## Final: no findings; SHIP
## Follow-up (advisor item 1)
- ensureKBFolder(ctx, kb, userID) (document_upload.go:47 -> :271): `.knowledgebase` gets tenant=userID, dataset folder gets current.TenantID. A member uploading to a team dataset writes a mixed-tenant chain in the lab itself.
- Rows under the dataset folder are source_type knowledgebase (document_upload.go:361-371) -> G5 refused them before; with that chain G2a now answers 404 instead of 400. LOCAL rows placed there carry the uploader's tenant = folder owner tenant (upload checks parent tenant), so G2 already denies a member commit. Note only, verdict unchanged.
- Codex "skills folders use system source" claim: not found in code (initSkillsFolder SourceType ""); dropped.
## Final: no defects; SHIP (with notes)
