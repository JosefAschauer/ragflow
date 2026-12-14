ROLE: read-only code reviewer, round 2 (round 1 was a design review). You review one Go diff in the ragflow_go lab repository. You change nothing.

TOOL LIMITS: you may not execute bash, sh, python or any script or `-c` snippet (a denied command ends your run with no output); reason from the source; mark behavioural claims as INFERRED. Prefer your own file tools (read_file) over shell commands; shell calls in the sandbox can fail with "connection reset". Do NOT read any `.git` file or directory: the worktree's `.git` points into another checkout and the read is denied. Web search only for public third-party documentation (WebDAV RFC 4918, the Google API error docs, the Go standard library). Queries contain no repository identifiers, paths or code. Never search for RAGFlow or this project's code; the repository is the only source for it. Cite the URL and mark the claim EXTERNAL; where it conflicts with the repo, the repo wins.

HARD FACTS (verified by the lead this session; do not re-derive):
- Worktree under review: /home/jo/rf/ragflow_go-rc68r1 (branch rc68/r1, commit 5237374e07, base a1b0d83c5c). Read files there.
- The full diff is the file /tmp/claude-1000/s/709174232050/scratchpad/rc68_r1.diff (1188 lines). `git show` fails in your sandbox; use this file.
- The approved design is /home/jo/rf/ragflow_go/docs/develop/audits/rc68_sync_20261214/DESIGN.md, including its section "Brief-time amendments" (binding). The implementer's report: /home/jo/rf/ragflow_go/docs/develop/audits/rc68_sync_20261214/impl_report.md. Round-1 design review: review_design_terra_r1.md in the same directory.
- CodeGraph indexes /home/jo/rf/ragflow_go-rc68r1 (synced this session). The MCP codegraph tool may answer from the main tree /home/jo/rf/ragflow_go, where branch-only symbols (ErrSourceDocumentGone, acceptedForSync, webdavSyncSession.Fetch) do not exist: read the worktree files for them.
- Build is `//go:build !ee`. `recordTaskEvent` is a no-op stub in this tree (internal/syncer/stub.go); the enterprise build supplies the real one. Stubs stay untouched (repository rule).
- Unit tier runs without network. The integration tier (tag `integration`) runs on a throwaway lab MySQL database. The gate's IT log shows `lab mysql: database goit_20261214082538_3650247` and 4 TestRC68 IT PASS lines; the gate's IT check itself matches only test names.
- The gate ran 22 mutants, all KILLED (patches + verdicts are in /home/jo/rf/ragflow-go-lab/build-wp17/rc68-evidence/mutants/ and mutants.tsv). You may read them.
- The syncer is not deployed in the lab. Live checks (a WebDAV sync with a failing file, a file deleted between listing and fetch, one prune run) are deferred to the P-SYNC deploy and are NOT in scope here.

FIRST STEP: impact analysis. For each changed production symbol (WebDAVConnector.OpenSync, acceptedForSync, buildDocument, webdavSyncSession.Fetch, ErrSourceDocumentGone, SyncRunner.processDocument, isGoogleRateLimited, mock Connector Fetch), find callers/readers (codegraph impact/callers, then grep for method-value or interface dispatch sites such as `Fetcher` type assertions). Report it in a section "Impact checked".

NAMED QUESTIONS (answer each explicitly, with file:line evidence):
1. Should the gone-skip in sync_runner.go processDocument also log through `common.Warn` (sync_runner.go already uses it), given that `recordTaskEvent` is a no-op in `!ee`, so the lab binary and the deferred live check would otherwise have no evidence of the skip?
2. Does the new sync-side listing filter (acceptedForSync: size > 0 and size <= min(sizeThreshold, maxWebDAVResponseSize)), together with the unchanged prune filter, keep the prune retain set a superset of the sync set for every input (missing size, size 0, size between the two limits, threshold above or below the cap, extensions)? A file that sync stops delivering but prune still retains is acceptable; the reverse (prune deletes something sync delivers) is a defect.
3. Is the `[ERROR]` defer in processDocument still silent on the gone mapping? Check the explicit `return …, nil` against the shadowed inner `err` and the named return the defer reads.
4. Do the IT cells (internal/service/document/rc68_sync_skip_integration_test.go) really run on MySQL through `rc68MySQLFixture` (or whatever fixture they use), not SQLite or an in-memory DB? Trace the fixture to the DB open.

ALSO CHECK: the lazy-fetch contract end to end (FetchRef set, Blob nil, empty Fingerprint → the document sink hashes the fetched body; is the session that OpenSync returns the Fetcher the runner type-asserts?); the 404 → sentinel mapping (pointer type `*webdavStatusError`); the empty-body and over-cap errors; the Google rate-limit change in gmail.go (does the added `return true` widen 403 handling beyond the intended reasons?); the rewritten webdav_test.go assertions (do they still test what they tested, or were they weakened?); any mutant whose kill depends on a test that would pass for a wrong reason; surviving-mutant ideas the gate did not try.

OUTPUT: start with a verdict line `VERDICT: SHIP | SHIP WITH CHANGES | DO NOT SHIP`. Then "Impact checked", then the 4 named answers, then findings. Each finding in this fixed shape:
UNIT: <file or symbol>
VERDICT: <Blocker | High | Medium | Low>
REASON: <one or two sentences>
EVIDENCE: <file:line or quoted code; INFERRED if behavioural and not read>
SCOPE: <what a fix may touch>
Report all findings in one pass. No praise, no summary of the diff.
