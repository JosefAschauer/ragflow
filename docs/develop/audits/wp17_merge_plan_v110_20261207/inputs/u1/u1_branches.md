ITEM: Branch coordination before U0
ANSWER: No lab branch lands before U0. Active lab branches p-parsers/rc408, prc267/go, r1/revendor, rc507/go, u0/revendor are ancestors of spike/go-qdrant-rc1 (ahead=0), and their worktrees are clean. Unmerged lab branches, all parked by a recorded decision: rc19/detector (6 commits, sidecar-only detector; register :1177-1188, resumes only with the RC-19 epochs, then rebases after U3); lab/rc192-c-dompurify (1 commit, web; ledger :1327 "reversible alternative", rebases after U3 if ever chosen); fix/retrieval-none-doc-filters (2026-09, Python era, obsolete). The other --no-merged refs are prod branches in the shared repository (ragflow_p1 worktrees) and the 2026-09 backups. Code freeze on spike/go-qdrant-rc1 from U0 until the merge-back of wp17/merge-v110.
EVIDENCE: `git for-each-ref --no-merged=spike/go-qdrant-rc1 refs/heads`; `git rev-list --count` per branch; `git cherry` shows all rc19/rc192-c patches unapplied (by design); `git worktree list`.
METHOD: git
FLIPS: none
UNREAD: none
