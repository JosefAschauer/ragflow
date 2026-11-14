Reviewer: codex gpt-6.1-sol (profile: default)
(TIER: regular. Codex exit 0. Tree untouched: git status shows the 7 untracked entries that were there at the start. Raw Codex output: /tmp/claude-1000/-home-jo-rf-ragflow-go/d17595e5-cd67-4759-9ae0-88f880357782/scratchpad/codex_rc146_design_r1.out. Every Codex finding was re-read against the code. One premise was killed (Codex F2, now F10) and two findings were downgraded. Findings marked [own] come from my verification pass.)

## Impact checked
- `codegraph callers`, run by me:
  - convertFiles → LinkToDatasets :168, plus fork_snapshot_test :225.
  - deleteDataset → DeleteDatasets, plus 6 tests.
  - ConnectorDAO.RebuildConnector → service connector.go:1149 → route POST /:connector_id/rebuild, plus 2 lockorder tests.
  - cleanupFileReferences → deleteDocumentFull :324, plus 3 tests.
  - deleteExternalData → deleteUserData :96.
  - InsertDocument → 5 service callers, plus 4 tests.
  - addFileFromKB: the service copy has 5 callers; the dao copy is called by InitDatasetDocs.
  - ensureKBFolder → UploadLocal :47, UploadEmpty :158, UploadWeb :286, insertSyncDocument sync_document.go:140, updateSyncDocumentFile :452.
  - UniqueDocumentName → convertFiles only.
- `codegraph impact`, run by me: convertFiles 4, deleteDataset 22, cleanupFileReferences 16, deleteExternalData 3. These match design §1.
- Codex ran `codegraph callers` / `codegraph impact` (its log shows `codegraph callers convertFiles`, `codegraph impact convertFiles` and others) and Serena on the Storage interface. Its own "Impact checked" section is one paragraph with no per-symbol list.
- Code I read directly:
  - Storage: Copy in minio.go:448, s3base.go:324 (S3 and OSS), gcs.go:266, memory.go:244; s3base Put :101; gcs Put :77; oss.go:98-125.
  - Sync and connectors: sync_document.go:85-100 and :444-472; DeleteStale in sync_prune_service; service/connector.go:1136-1149.
  - Folders: locktest.go:62-115; renameDatasetFolder update.go:524-580; ensureKBFolder and newAFileFromKB document_upload.go:179-230; FileDAO.GetRootFolder dao/file.go:212-216.
  - Delete and read paths: user_delete.go:190-392 and :930-975; GetDocumentStorageAddress document_crud.go:24-56; file_commit.go:205-255.
  - Folder writers: skill_space.go:150-160 and :270-280.

## Findings (UNIT | VERDICT | REASON | EVIDENCE | SCOPE)

**F1 [Codex, verified; Medium] UNIT U1 | FIX**
- REASON: "the File's single File2Document" does not prove ownership.
- Scenario:
  1. A legacy File F belongs to A and is linked into B.
  2. A's owner document is deleted. cleanupFileReferences keeps F, because a mapping remains, and keeps (A,L).
  3. F now has one mapping, to B's linked document, so U1 takes (B,L) as the source.
  4. That key is either missing (copy-failed) or, with the r1-F1 collision, holds another B document's bytes, which U1 then copies silently into the new target.
- EVIDENCE: design.md:82-83; document_crud.go:604-614.
- SCOPE: the U1 source rule must also require the mapped document's dataset to be the dataset of the File's parent folder (the I1 check). Otherwise return `source-not-single-owner`. Add a pin: a legacy single-link remnant with a colliding (B,L) object → no copy.

**F2 [own; Low] UNIT U1 | FIX**
- REASON: the key probe checks only that no object exists, as upload does. U1 probes with the unique document name (file2document.go:238), and a legacy document whose name equals its key already blocks that key. The exposure needs a legacy document in the target whose name differs from its location (its location is the source's L).
- Scenario:
  1. B holds a legacy linked document named "x.pdf" with location "x(1).pdf" and no object at that key.
  2. A file named "x(1).pdf" is linked into B. Its unique name is "x(1).pdf", the probe finds no object, and the copy is written at "x(1).pdf".
  3. The legacy document now reads that copy's bytes.
- Uploads have the same exposure (r1 F1, reverse order).
- EVIDENCE: design.md:84; document_upload.go:88-93; file2document.go:262-264.
- SCOPE: the probe also rejects keys named by any Document of the target. The U3 DAO query already does this.

**F3 [Codex+own, verified; Medium] UNIT U1 | FIX**
- REASON: storage.Copy does not create the destination bucket on S3.
  - s3base.Copy calls CopyObject directly (s3base.go:324-340); Put creates the bucket first (:105-111).
  - Dataset creation makes no bucket (crud.go:260-265).
  - Result: on S3 multi-bucket, a link into a dataset that never had an upload fails as copy-failed. That is the operator's TCM Test shape.
- Other backends:
  - GCS Copy and Put create no bucket (gcs.go:77-87, :266-277), the same as upload.
  - MinIO (minio.go:452-463) and memory (memory.go:271-275) create it, so unit-tier pins cannot show the S3 failure.
- The claimed signature, `Copy(ctx, srcBucket, srcPath, destBucket, destPath) bool`, holds on all 4 backends.
- EVIDENCE: design.md:39, :84, §8.
- SCOPE: ensure the bucket in s3base.Copy, as MinIO does, or before the copy. Record that the unit tier cannot pin this.

**F4 [own; High, destroys data as written] UNIT U4 | FIX**
- REASON: U4 "cleans" "non-LOCAL File rows with no mapping". That set includes:
  - every dataset folder and every `.knowledgebase` root (source_type knowledgebase, type folder, no mapping: newAFileFromKB, document_upload.go:216-226);
  - the skills folder (source_type "system", skill_space.go:159);
  - every skill-space folder ("skill_space", :279).
- Deleting those rows orphans every File under them.
- Race: a live upload's File row is also unmapped between addFileFromKB's File Create (document_upload.go:261) and its mapping Create (:265). Deleting it leaves a dangling mapping, and GetDocumentStorageAddress then fails for that document (document_crud.go:37-40).
- EVIDENCE: design.md:139-140.
- SCOPE:
  - restrict the cleanup to type != folder AND source_type = knowledgebase;
  - add an age threshold or run with the app stopped;
  - state whether an object is removed. It must not be removed without the U3 check.

**F5 [own; Medium] UNIT U4 | FIX** — the state table is not exhaustive.
- (a) No state covers "another document of B names D's key AND S is missing". `colliding` needs S to copy from. `adopted-unverified` requires that no other document names the key. `source-lost` requires that no object exists.
- (b) No state or S covers a File whose parent folder resolves to no current dataset. Two causes:
  - The owner dataset was deleted: its folder row is deleted by name (crud.go:619-621), while U2 keeps the File row. U2 itself creates this shape.
  - The dataset was renamed: see F7.
- (c) The conditions overlap and precedence is undefined. Example: two legacy documents in B name the same L from different sources, with no object at L. Both match `copied` and, through the other document, `colliding`.
- EVIDENCE: design.md:123-137.
- SCOPE: add reported states for (a) and (b); define precedence; classify against one snapshot so that dry-run equals apply.

**F6 [Codex, verified; downgraded to Medium] UNIT U4 | FIX**
- REASON: "bytes differ from S" is treated as a collision, but it also means an older version.
  - Sync rewrites the shared File's location to the owner document's new key (updateSyncDocumentFile, sync_document.go:444-472).
  - A byte-correct v1 workaround copy in B is then classified `colliding`, repointed to v2 and marked for reparse.
  - This is not destructive, because the table does not delete the old object, but it silently changes content.
- REASON: S is defined as the owner bucket + file.location. A file commit changes only File.location (file_commit.go:233-238), so S then names a key that does not exist in the owner bucket. Pairs land in `source-lost` or `adopted-unverified` while the source still exists at the owner document's location.
- EVIDENCE: design.md:129, :136.
- SCOPE: define S as the owner document's (kb_id, location). "Bytes differ, no other document names the key" becomes its own reported state, with no repoint.

**F7 [own; Medium] UNIT U4 | FIX**
- REASON: matching the owner by folder name is unsound after a dataset rename.
  - The dataset folder is rooted under the uploader's own root. ensureKBFolder is called with userID (document_upload.go:47, :158, :286), and GetRootFolder looks up `tenant_id = userID` (dao/file.go:212-216).
  - renameDatasetFolder renames only the folder under the dataset tenant's root (update.go:524-580).
  - So after a rename, every member-uploaded File sits under a folder with the old name, which matches no current dataset. Every such pair is unclassifiable (F5b) or wrongly treated as foreign.
- Worse variant: a new dataset reuses the old name. A pair (F under the stale folder "X", D in the renamed dataset Y) is then foreign with S = the new X's bucket + L. If the new X has an object at L, the bytes differ → `colliding` → D is repointed to the new X's unrelated bytes.
- EVIDENCE: design.md:123-127.
- SCOPE: resolve a folder's dataset only when exactly one current dataset matches and the create_time order agrees; otherwise `owner-undecided`. Add a pin: renamed dataset + member-root folder (+ name reuse).

**F8 [Codex, verified; Medium, pre-existing] UNIT U2/U3 (+ §8 OSS) | FIX or SCOPE**
- REASON: OSS shared-bucket mode drops the logical bucket from the key (oss.go:98-109).
  - deleteDataset removes (kb, doc.location) for each document before RemoveBucket (crud.go:546-563), and OSS RemoveBucket refuses in this mode (oss.go:122-125).
  - Deleting dataset B with a legacy linked document at L therefore removes the one physical object that A's document reads.
  - The design claims otherwise: §3 says "Dataset delete removes the whole bucket and needs none", and §8 says U1 "should hold there".
  - U3's per-dataset query cannot protect another dataset's document in user delete either.
- EVIDENCE: design.md:113-114, :202-203.
- SCOPE: either apply the object predicate per document in deleteDataset too, with a cross-dataset key check on shared-bucket backends, or state that U2/U3's legacy safety excludes OSS shared mode.

**F9 [Codex+own; Medium] UNIT pin table | FIX** — missing cells and mutations that would not fail:
- File-row failure after a committed insert: dropping the rollbackAddFileFromKBError call fails no pin. P4 covers only insert failure.
- More than one mapping → `source-not-single-owner`: P14 covers zero mappings only, so the mutation "take mappings[0]" survives.
- Skip when target == owner dataset: the mutation "remove the skip" survives.
- Virtual source (empty location): rows only, no Copy. No pin.
- Content-hash carry: the mutation "drop the carry" survives.
- U2 positive cell on rebuild (an own, unmapped knowledgebase File row IS deleted): I found no test that asserts it (grep-based: connector_lockorder_test.go migrates File but asserts no File rows). For dataset delete the cell already exists: rename_folder_test.go:298 asserts B's File row is gone.
- U3 "query error → object kept": no pin.
- P6: its mutation, "revert U1 to the shared shape", stops failing once U2 lands, because U2 keeps A's File row and A's bucket is untouched. P6 bites only in the U1-alone PR.
- The cells listed under F1, F2, F5 and F7.
- EVIDENCE: design.md:164-181.
- SCOPE: pin table only.

**F10 [Codex F2 premise killed; residual Low] UNIT U1 | FIX (failure-state list)**
- Codex's cancellation scenario cannot happen: convertFiles runs under context.WithoutCancel (file2document.go:166-168).
- Residual risk: if rollbackAddFileFromKBError itself fails (a DB error), the upload pattern still removes the object (document_upload.go:113-118). That leaves a counted Document with no blob, and this is not a named state.
- EVIDENCE: design.md:86-91; document_crud.go:566-571.
- SCOPE: keep the object when the row rollback fails, and name a `rollback-failed` state.

**F11 [Codex, verified; downgraded to Low] UNIT U3 / §8 file commit | NOTE**
- REASON: a file commit rewrites File.location to `.objects/<hash>` in the folder bucket (file_commit.go:209-238) and leaves Document.location alone. That breaks I1's `file.location == document.location`.
- Consequence: cleanupFileReferences then removes (kb, file.location), which does not exist, and the document's real blob leaks. This is a leak, not data loss, so it does not block. U1 reads the source from the document's location and is unaffected.
- EVIDENCE: design.md:18, :210; document_crud.go:629-636.
- SCOPE (optional): in cleanupFileReferences, key U3 on the deleted document's location, which deleteDocumentFull has, instead of file.location.

**F12 [own; Low] UNIT U1 | FIX (one sentence)**
- REASON: the design names only the content hash as carried over. If an implementer also carries the source document's source_type (a connector "<source>/<id>"), a connector bound to the target dataset will delete the copy, either by prune (DeleteStale lists by kb + source_type) or by rebuild (connector.go:1136-1137).
- EVIDENCE: design.md:85; entity/document.go:31.
- SCOPE: U1 text — the copy must get source_type local, the column default.

**F13 [own; Low] UNIT §3 user delete / §8 | NOTE**
- REASON: U1 turns §8's "orphan File rows of a member's documents in another tenant's dataset" into a consequence of linking.
  - A copy that user U creates in tenant T2's dataset gets a File row owned by T2 (addFileFromKB with kb.TenantID).
  - Deleting U removes the document and the mapping (user_delete.go:932) but not that File row.
- The §3 table ("the user's File rows") and §8 ("unrelated to linking") are therefore inaccurate. The impact is one unmapped row.
- EVIDENCE: design.md:102, :207-209.
- SCOPE: wording only. U4's cleanup covers these rows once F4 is fixed.

**F14 [own; Low] UNIT U2 | NOTE**
- REASON: file and file2document are not in the L18 rank, and locktest.Record records only ranked tables (locktest.go:66-68). The new check is therefore invisible to the lockorder tests.
- A plain SELECT (consistent read) inside the transaction adds no locks and no L18 risk.
- SUSPECTED, not reproduced: a `DELETE ... WHERE NOT EXISTS (SELECT ... file2document)` form would take shared next-key locks on file2document under REPEATABLE READ, and could deadlock against cleanupFileReferences' autocommit F2D/File deletes.
- EVIDENCE: design.md:107-109.
- SCOPE: specify the form: SELECT first, then delete by ids.

Killed: Codex F2 (compensation running on a cancelled context). The link path runs under WithoutCancel; the residual risk is F10.

## Per-unit verdicts
- U1: SHIP WITH FIXES (F1, F3 required; F2, F10, F12 small).
- U2/U3: SHIP WITH FIXES, pending the OSS shared-mode decision (F8); F14 is a one-line spec.
- U4: REWORK (F4 first, then F5, F6, F7).
- U5: no findings.
- Pin table: FIX (F9).

## Answers to the six questions
1. On U1's rows, I1 holds for every listed delete and read site:
   - syncer prune and rebuild select by connector source_type (safe given F12);
   - updateSyncDocumentFile uses the synced document's own single mapping;
   - user delete removes the copy's own key.

   Two exceptions: file commit breaks I1 (F11, leak only), and user delete orphans the copy's File row (F13).
2. U1's predicate and placement are right; P12 and P13 bite. Gaps are F1 (ownership), F2 (probe), F3 (S3 bucket), F10 (rollback failure) and F12 (source_type). doc_num is balanced: InsertDocument adds 1 (document_crud.go:411-419) and deleteDocRecordWithCounters subtracts 1. No dataset size counter is touched.
3. The U2/U3 predicates are correct on MinIO, S3, GCS and memory for all four paths, and incomplete on OSS shared mode (F8). A plain SELECT adds no L18 risk (F14).
4. U4: the table is not exhaustive (F5), the owner rule fails after a rename (F7), "bytes differ" conflates versions and S uses file.location (F6), and the unmapped-row cleanup deletes folders (F4).
5. Pins: see F9.
6. Out of scope: OSS shared-bucket mode blocks the legacy-safety claim of U2/U3 (F8). File-commit drift does not block (F11). The other exclusions hold.

## Verified clean
- Hard facts re-read in code:
  - FileSourceLocal == "" (dataset.go:136-139);
  - the convertFiles shape (link without copy, Location = file.Location);
  - the upload probe at :88-93;
  - addFileFromKB's File(knowledgebase) + F2D;
  - deleteDocRecordWithCounters runs before cleanupFileReferences (:320-324);
  - the remove-on-last-link rule at :608-634.

  The action-cell.tsx lines and "upstream unchanged" were taken as given and not re-read.
- The Copy signature holds on all 4 backends.
- The upload compensation sequence (document_upload.go:103-119).
- GetDocumentStorageAddress fails when a mapping points at a missing File row, and falls back to (kb_id, location) when there is no mapping. User delete's order (mappings before rows) is therefore safe, as the design claims.
- Dataset names are unique per tenant (crud.go:266-268).
- File SourceType writers: "", knowledgebase, system, skill_space. No Go code writes "s3".

## Tests touched
None (read-only design review).

## Verdict
SHIP WITH FIXES overall; U4 is REWORK. The ownership model (a') stands. Codex's verdict was REWORK. I differ because its one cross-unit premise (Codex F2) does not hold, and every other finding can be fixed inside its own unit without changing the design choice.
