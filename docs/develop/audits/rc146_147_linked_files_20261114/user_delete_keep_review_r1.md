Reviewer: codex gpt-6.1-sol (profile: default)

# Review r1: docs/develop/audits/rc146_147_linked_files_20261114/user_delete_keep_design.md (design v1)

Codex verdict: REWORK (F2 rated BLOCKER). I re-verified every finding and added F5, F7-F10. Codex left the tree untouched (`git status`: only untracked files that were already there).

## Impact checked
- `codegraph callers loadUserDeletionData`: deleteUserData (user_delete.go:72) and refusalData (user_delete_refusal_test.go:58).
- `codegraph callers deleteExternalData`: deleteUserData (:96).
- `codegraph callers deleteDatabaseRows`: deleteUserData (:109), deleteRowsInTx (user_delete_refusal_test.go:83), TestDeleteUserRowsFollowTheLockOrder (user_delete_lockorder_test.go:62).
- Together these confirm design lines 41-43.
- Readers of data.files and data.fileIDs, found by grep (field literals, non-test files in internal/admin): :266-270 (load), :311, :402, :418, :921, :988, :1019, :1025. This matches design line 44, and no other package reads them.
- Codex also ran CodeGraph impact, callers, callees and node on planLinkedFileRepair, applyLinkedFileRepair, GetDocumentStorageAddress, cleanupFileReferences, convertFiles and fileResource. It used Serena for the conversion reference. Its report names no callers for these.
- L18: file and file2document are not in the rank map (internal/dao/locktest/locktest.go:23-31).
- Knowledge compile (:121-134) and the fork rows are scoped by document or dataset, so this change does not affect them.
- Writers of LOCAL non-folder Files (for the L3 question):
  - file_upload.go:153-163 is the only one (design.md:96-99 lists the others as folders or knowledgebase rows).
  - It sets tenant_id from TenantIDFromContext, or userID when that is empty (file_upload.go:31-34).
  - In this tree, resolveUserAuthTenant is the `!ee` stub that returns "" (service/stub.go:17, :81). So TenantID = userID = the uploader's tenant, and tenant ids equal user ids (user.go:217).

## Findings

F1 | UNIT: L2, commit items | VERDICT: FIX | VERIFIED
REASON: Skipping the :1019 delete does not keep a kept File's commit items. Commits are selected by author, or by folder_id among the user's fileIDs and datasetIDs. Their items are then deleted by commit_id at :1016, before :1019 runs. A kept LOCAL File sits under the deleted user's folders, so its items go at :1016. The :1019 skip only keeps items in commits that survive.
EVIDENCE: user_delete.go:920-927, :1016, :1019, :1022; design :56, :71. Readers by file_id exist (dao/file_commit.go:184, :191, :204; handler/file_commit.go:622).
SCOPE: The design must choose one of two options:
- (a) Drop commit items from the rule and the :1019 skip, and state that the history goes with the deleted user's folder commits.
- (b) Also keep the commit headers that hold kept items.
Either choice needs its own pin.

F2 | UNIT: L3, owner-gone predicate | VERDICT: FIX (Codex: BLOCKER) | VERIFIED for the ee build, not reachable in this tree
REASON: "The tenant row is missing" does not imply "the owner is gone" when tenant_id and created_by can differ.
- Codex's scenario: member Y, active in X's tenant, uploads F (tenant X, created_by Y). The user delete of X keeps F, because the load at :262-265 reads by tenant. After Y's last document is gone, owner-gone removes F. fileResource still resolves Y as owner from created_by (database_source.go:1245-1247), and the policy grants owner access (policy.go:590-591).
- The inverse: a kept File that X created in a live tenant T never qualifies. Its parent folder, also X's, is deleted at :1025, so the File leaks in T.
- Why I downgraded: in this tree (`!ee`) the session tenant is empty, so a LOCAL File's tenant_id always equals created_by (see Impact checked). Both cross cases need the ee build.
- Separately, design :145 ("fileResource finds no owner") is wrong: the owner resolves to created_by.
EVIDENCE: file_upload.go:31-34, :153-158; service/stub.go:17, :81; user_delete.go:262-265; database_source.go:1245-1247; policy.go:590-591; design :106, :145.
SCOPE: Record the `!ee` invariant (LOCAL tenant_id == created_by == uploader) as the basis for safety, and add "created_by has no user row" to the predicate so an ee build is safe too. Correct :145. Pin the live-creator/missing-tenant cell as not reported.

F3 | UNIT: L3, object address and overlap | VERDICT: FIX | VERIFIED
REASON: owner-gone admits "a non-folder File" of any source type but always removes (parent_id, location).
- That is the LOCAL address only.
- A knowledgebase File's object is at (kb_id, location).
- A knowledgebase File with no mapping is already the unmapped-file state, so one row would get two entries with different actions.
EVIDENCE: document_crud.go:43-48, :645-646; linked_file_repair.go:264-277, :330; design :106.
SCOPE: Restrict owner-gone to non-folder Files with source_type "" or "local", state the precedence over unmapped-file, and pin a knowledgebase row as not owner-gone.

F4 | UNIT: L0/L1, race statement | VERDICT: FIX | VERIFIED
REASON: The window in which an object is lost starts at the load-time read, not "after the object loop".
- L1 uses the load-time set. A link committed after that read loses its object, while L2 keeps its row and mapping. K7 has exactly that shape and asserts only rows.
- Removing objects after commit would not close the race either. convertFiles reloads the File and creates the mapping later, without synchronizing with user delete.
EVIDENCE: design :80-87, :131; user_delete.go:91-96 (fork purge, document objects and dataset buckets run before the :402 loop); file2document.go:235-237 (reload), :268-271 (mapping create).
SCOPE: Fix the race text and the closure claim, and make K7 assert G's object outcome. Optionally read L1's set immediately before :402 to shrink the window.

F5 | UNIT: L2, reverse race | VERDICT: FIX | VERIFIED
REASON:
- F is kept at load, so L1 keeps its object.
- User-2 deletes D2 before the transaction. cleanupFileReferences unlinks it and keeps the LOCAL row.
- L2 finds F unmapped and deletes the row at :1025.
- The object at (P, f.pdf) is left with no row. owner-gone works from File rows, so nothing can ever find the object.
EVIDENCE: document_crud.go:601, :624-625; user_delete.go:1025; design :71, :106.
SCOPE: Make L2's kept set the load-time set UNION the in-transaction set; the leftover unmapped row then goes to L3. K7 still kills "use the load-time set in L2". Add a pin: mapping removed between the reads, then F's row and object both kept.

F6 | UNIT: L0, query shape | VERDICT: FIX | VERIFIED
REASON: The SQL shown selects DISTINCT file_id, but the next sentence filters (file_id, document_id) pairs in Go. These are different result shapes.
EVIDENCE: design :74-76.
SCOPE: Write the pair query (JOIN document, no NOT IN), then filter and deduplicate in Go.

F7 | UNIT: L2, snapshot semantics | VERDICT: NIT | SUSPECTED (default REPEATABLE READ assumed; grep found no isolation override in internal/dao or internal/server)
REASON: Under REPEATABLE READ, a plain SELECT in the transaction reads the snapshot fixed by the first plain read (:834). The :988 DELETE is a current read and removes a mapping committed after that snapshot. The re-read narrows the race less than the design suggests.
EVIDENCE: user_delete.go:834, :988, :1025; design :86.
SCOPE: State this as part of the recorded race. No placement change helps short of a locking read, which the design rightly avoids.

F8 | UNIT: Rule, knowledgebase rows | VERDICT: NIT | VERIFIED
REASON: "The surviving document still reads its source" does not hold for a legacy knowledgebase row H.
- The read path ignores non-LOCAL Files and reads (doc.kb_id, doc.location).
- :403 already skips knowledgebase objects.
- Keeping H only lets U4's repair still see D2's pair as owner-gone, adopted-unverified or source-lost.
- H's real source object in user-1's dataset bucket is removed at :382 either way.
EVIDENCE: document_crud.go:43-54; user_delete.go:382, :403; design :58-63.
SCOPE: Give the real reason (repair visibility) or drop knowledgebase rows from the rule.

F9 | UNIT: L1, folder-bucket skip | VERDICT: NIT | VERIFIED
REASON: RemoveEmptyBucket refuses a non-empty bucket, so the skip only keeps the log clean; it is not a safety measure. Also, "fails today" is wrong: today the object is removed first, so the bucket is empty.
EVIDENCE: storage/minio.go:412-437; storage/s3_test.go:352; design :89-91. The existing test pins RemoveEmptyBucket for a folder without kept Files (user_delete_test.go:262).
SCOPE: Wording only.

F10 | UNIT: L3, repair snapshot | VERDICT: NIT | VERIFIED
REASON: loadRepairSnapshot loads only knowledgebase non-folder Files, and the unmapped scan runs only unscoped. owner-gone needs a LOCAL File load plus tenant and user lookups. The design says neither, nor what a --datasets scoped run does.
EVIDENCE: linked_file_repair.go:330, :265.
SCOPE: L3 text.

F11 | UNIT: Pins | VERDICT: FIX | VERIFIED
REASON: Two named mutants survive their own pins, and several cells have no pin.
- K2's mutant, "build L0 from all mappings", survives K2: F stays kept through D2, and D1's mapping goes by document_id at :985. A pin needs a File mapped ONLY by a deleting document (G<-D1), asserting that G is removed.
- K9 does not kill "omit the tenant check"; only K10 does.
- Missing cells:
  - a document of user-2 inside user-1's deleting dataset mapping F. It is in documentIDs via :210-222, so it must not keep F; this pin kills "surviving = created_by != user";
  - an L0 error on the in-transaction read;
  - the reverse race (F5);
  - a knowledgebase unmapped row that must not be owner-gone (F3);
  - live creator with the tenant missing (F2);
  - owner-gone with its object already missing;
  - commit items, per the F1 decision.
EVIDENCE: design :123-135; user_delete.go:210-222, :985.
SCOPE: Pin table only.

## Verified clean
- The core rule is correct. A surviving document is a Document row that exists and is not in data.documentIDs, and documentIDs includes other users' documents in the deleting datasets (:203-225). A dangling mapping does not keep a File, because of the JOIN document.
- Deleting the parent folder rows is safe: GetDocumentStorageAddress reads only the mapping and the File row (document_crud.go:32-48).
- Every reader of data.files and data.fileIDs is listed in the design, and none outside user_delete.go exists.
- L18 holds: file and file2document are unranked, so a plain read matches U2.
- Option (b) over (a) is sound in principle: it touches no hot-path writers and reuses the dry run and refuseWhileTasksRun (linked_file_repair.go:162-197). That holds only once F2, F3 and F10 are fixed, and the writer evidence for its safety is the `!ee` invariant above.
- Production reference (file_service.py:692-706): it keeps any File still mapped after deleting mappings by document id only, which matches design :36-37.

## Tests touched
None. This was a design review; no tests or mutations were run.

## Verdict
SHIP WITH FIXES, against Codex's REWORK. I downgraded because Codex's blocker (F2) cannot happen in this `!ee` tree: a LOCAL File's tenant_id always equals its creator, and the L0-L2 structure holds.
Before code, a v2 must:
- settle F1 (commit items);
- fix L3 (F2, F3, F10);
- make L2's kept set the load-time set union the in-transaction set, and correct the race text (F4, F5);
- fix the pins (F11).
Remaining risk after these fixes: a link racing user delete. That class already exists and is named out of scope in design §8; it is not introduced here.
