# RC-146 / RC-147 linked files: fix design v1.1 (2026-11-14)

Replaces v1 (`ac47883e2`) in full. Folds `design_review_r1.md` (F1-F14) and the main agent's predicate finding. No code
changed. Branch `spike/go-qdrant-rc1`; upstream `origin/main` f9a53a377. Inputs: `enumeration.md`, `review_r1.md`,
`design_review_r1.md` in this directory; register entries RC-146 and RC-147. Author: Fable (design agent). Re-checked
by the main agent: `FileSourceLocal == ""` (`entity/dataset.go:136`); `s3Base.Copy` creates no bucket
(`s3base.go:324-340`, `Put` does at `:105-111`); dataset folders are `knowledgebase` rows with an empty location
(`document_upload.go:214-226`); the create-time owner rule: upload inserts the Document before `addFileFromKB`
(`document_upload.go:103,112`), both timestamps from `autoModelTime` (`entity/base.go:69-80`), and the Python fork
writes in the same order (`ragflow_p1` `file_service.py:686-688`), so imported rows obey it too.

## Changes from v1

| Finding | Resolution |
|---|---|
| Predicate (main agent) | U1 branch is `file.SourceType == "knowledgebase"`, not `!= ""`. §2 |
| F1 | U1 source rule adds the ownership check `document.create_time <= file.create_time`; pin P15. §2 |
| F2 | Key probe also rejects keys named by a Document of the target (U0 query); pin P16. §2 |
| F3 | New unit US: `s3Base.Copy` ensures the destination bucket as its own `Put` does. Unit tier cannot pin it. §2, §7 |
| F4 | U4 cleanup restricted to non-folder `knowledgebase` rows older than a threshold; no object is ever removed. §4 |
| F5 | U4 states are exhaustive, with precedence, decided from one snapshot. §4 |
| F6 | S is the owner document's `(kb_id, location)`; "bytes differ" is its own state with no repoint. §4 |
| F7 | Owner rule is the create-time order; the folder name only corroborates, and only when exactly one dataset older than the File matches. §4, pins P27-P28 |
| F8 | Decided: OSS shared-bucket mode is excluded from the legacy-safety claim of U2/U3, with evidence. §3, §8 |
| F9 | Pin table rewritten; every listed mutation fails its cell; cells added. §6 |
| F10 | New state `rollback-failed`: the object is kept when the row rollback fails. §2 |
| F11 | Noted, not adopted (leak only; changing the `cleanupFileReferences` signature is outside the minimal diff). §8 |
| F12 | The copy leaves `source_type` unset (column default `local`); pin P11. §2 |
| F13 | §3 and §8 wording corrected; U4's cleanup covers the row. |
| F14 | U2 form specified: plain SELECT, then delete by ids. §3 |

## Decision in one paragraph

Linking a dataset file (`source_type` `knowledgebase`) becomes a **dataset copy written the way an upload writes**: the
blob is copied server-side into the target bucket at a key free there, the new Document names that key, and it gets
**its own File row** in the target dataset's folder through the existing `addFileFromKB`. This restores the invariant
the upstream delete paths were written against:

> **I1.** A `knowledgebase` non-folder File has exactly one File2Document, to the Document it was created for; the blob
> is at `(document.kb_id, document.location)`.

Under I1 the three read resolvers and `SourceRef` are correct as written and are not changed. Because an upstream PR
ships no repair step, the delete paths also get two small predicates that keep them safe on rows that already violate
I1. Existing lab rows are fixed by an explicit one-time repair; there is no read-time fallback.

## 1. Impact analysis (CodeGraph `callers` and `impact`)

| Symbol | Non-test callers / impact | Tests reached |
|---|---|---|
| `File2DocumentService.convertFiles` (`service/document/file2document.go:181`) | `LinkToDatasets` `:168` → `handler/file.go:593` → route `router.go:471`. Impact: 4 | `TestLinkAndSyncInsertsWriteTheForkSnapshot` (`fork_snapshot_test.go:213`); fixture is a LOCAL file, stays on the unchanged path |
| `s3Base.Copy` (`storage/s3base.go:324`) | `s3Base.Move` `:346`; interface `types.go:103`. Impact: 8 | `copy_source_test.go` (2 tests) |
| `DatasetService.deleteDataset` (`service/dataset/crud.go:506`) | `DeleteDatasets` `:493` → `handler/dataset.go:787`. Impact: 22 | `crud_delete_test.go`, `crud_vision_delete_test.go`, `crud_delete_lockorder_test.go`, `crud_visual_graph_delete_test.go`, `update_test.go`, `rename_folder_test.go`, `lock_order_mysql_integration_test.go` |
| `ConnectorDAO.RebuildConnector` (`dao/connector.go:294`) | `service/connector.go:1149` → handler `connector.go:406` → route `router.go:679`. Impact: 9 | `connector_lockorder_test.go` (2), `connector_syncer_test.go` (3) |
| `DocumentService.cleanupFileReferences` (`document_crud.go:578`) | `deleteDocumentFull` `:324` → `DeleteDocument`, `DeleteDocuments`; syncer prune. Impact: 16 | `TestCleanupFileReferences_*` (3), `TestDeleteDocumentFull_*` |
| `userDeletionData.deleteExternalData` (`admin/user_delete.go:280`) | `deleteUserData` `:71` → `DeleteUser` `admin/service.go:314`. Impact: 3 | `user_delete_test.go` (11), refusal tests, 2 MySQL integration tests |
| `labdata` `Importer.plan` (`importer.go:545`), `exportTables` (`export.go:686`) | `Import` `:364`, manual runner only | `importer_test.go`, `export_test.go` |

New symbols: `DocumentDAO` query "is this key named by another document of this dataset" (beside `NameExistsInKB`,
`dao/document.go:634`); one unexported `DocumentService` copy method; the repair function and its command entry.

Called, not changed: `storage.Copy` on MinIO/GCS/memory, `InsertDocument` (5 non-test callers), `addFileFromKB` (5),
`ensureKBFolder` (5), `UniqueDocumentName` (1), `storageObjectPath`, `removeObjectBestEffort`,
`rollbackAddFileFromKBError`.

Explicitly unchanged: `GetDocumentStorageAddress`, `ResolveDocumentStorage`, `FileService.GetStorageAddress`,
`labdata.SourceRef`, `RemoveDocumentKeepFile`, `loadUserDeletionData`.

## 2. Q1: ownership model

| Criterion | (a') copy, own File row (chosen) | (a) copy, shared File row | (b) shared blob, owner reference | (c) refuse the link |
|---|---|---|---|---|
| Read path | unchanged | unchanged | 3 resolvers + `SourceRef` change | unchanged |
| Deletes | correct as written on new rows | 4 sites change; `cleanupFileReferences` must remove the document's own key on every delete, after the row is gone (`document_crud.go:320-324`) | link counting at every site; owner-dataset delete needs a hand-over (a copy anyway) or a bucket that outlives its dataset | unchanged |
| Schema | none | none | owner column on `file`, Go and Peewee sides (`parent_id` is a folder id, `document_upload.go:251`) | none |
| Breaks on | nothing found | shared row's parent dangles when the owner dataset goes (`crud.go:619-621`) | `updateSyncDocumentFile` (`sync_document.go:468`), file commit, replace mode removing the owner (`file2document.go:204-215`) | the operator's use (12 books, TCM → TCM Test) |
| Link vs delete race | no shared state after the copy | shared row | shared count and blob | none |
| Storage | one copy per link | same | none | none |
| Upstream diff | 1 branch + 1 helper | 5 sites | largest | 1 check |

I1 is upstream's own assumption: the web UI hides link and selection for dataset files
(`web/src/pages/files/action-cell.tsx:61,103`, `hooks.ts:23`), `DeleteFiles` skips them (`file_delete.go:47-48`),
dataset delete and rebuild hard-delete the File row with no link check. Only the API lacks the guard. (c) is rejected
because it removes a capability the operator used on purpose.

Storage cost: about 300 MB for 12 books (register RC-146). The copy is server-side; no bytes pass through Go.

**Behaviour changes to accept (operator decision):**
1. Re-linking the same dataset file into the same target makes another copy with a unique name, as a second upload
   would. Today that link produces an unreadable document.
2. `kbs_info` (`file_folder.go:182`) lists only the owning dataset for a dataset file; the copy appears under the
   target's folder.
3. Replace mode no longer removes the owning document of a dataset file. It still moves links of LOCAL files.

### The link step (U1)

- **Predicate: `file.SourceType == "knowledgebase"`.** Reach: `convertFiles` receives only non-folder leaves
  (`getAllInnermostFileIDs`). Non-folder File writers in Go write `""` (`file_upload.go:163`, `dao/file.go:419`) or
  `knowledgebase` (`document_upload.go:259`, `dao/file.go:632,676`). `system` and `skill_space` are folder rows only
  (`skill_space.go:159`, `:279`); nothing writes `s3`. A non-empty other value stays on the existing path, unchanged.
- The branch comes **before** the replace loop (the File is loaded after it today, `file2document.go:220`, when the
  owner may already be gone).
- **Source rule:** the File has exactly one File2Document, and that document's `create_time <= file.create_time`. Every
  writer creates the Document before its File (upload `document_upload.go:103,112`; sync; `InitDatasetDocs`; the Python
  fork `file_service.py:686-688`), and a legacy link created its Document after the File existed. Otherwise the state is
  `source-not-single-owner`. The folder name is not used here: dataset folders live under the uploader's root and go
  stale on rename (F7). Clock skew between servers can only turn a sound pair into a refusal.
- Source address: the owner document's `(kb_id, location)`. Target equal to the owner's dataset is skipped.
- Key probe: the upload's loop (`document_upload.go:88-93`), with one more reject: a key named by any Document of the
  target (U0).
- Order: probe → `Copy` → `InsertDocument` → `addFileFromKB` under `ensureKBFolder`. The new Document carries the
  source's content hash and leaves `source_type` unset (default `local`, `entity/document.go:31`): a carried connector
  source type would let a connector bound to the target prune or rebuild the copy away.
- A source with an empty location (`UploadEmptyDocument`) is copied as rows only.
- Failure states, each logged with file, source and target:

| State | Leaves |
|---|---|
| `source-not-single-owner` | nothing |
| `copy-failed` (source object missing or storage error; `Copy` returns only a bool) | nothing |
| `insert-failed` | copied object removed (`document_upload.go:105-108`) |
| `file-row-failed` | Document rolled back (`rollbackAddFileFromKBError`), object removed |
| `rollback-failed` | Document row and object both kept (a counted document with its blob), reported |

### S3 destination bucket (US)

`s3Base.Copy` calls `CopyObject` directly (`s3base.go:324-340`), while `Put` creates the bucket first (`:105-111`) and
dataset creation makes none. On S3 multi-bucket a link into a dataset that never had an upload would fail. Fix in
`s3Base.Copy`: ensure the destination bucket, as `Put` and MinIO `Copy` (`minio.go:452-463`) do. GCS creates no bucket
in `Put` or `Copy`: same as upload, left alone.

## 3. Q2: File and File2Document rows on each delete

On I1 rows (everything U1 writes):

| Path | Rows | Blob |
|---|---|---|
| Dataset delete | its documents, their mappings, their own File rows | its bucket |
| Connector rebuild | same for rebuilt documents (the copy has `source_type` `local`, so a rebuild never selects it) | none (unchanged) |
| Document delete | mapping and File row (always the last link) | `(kb, file.location)`, the document's own key |
| User delete | the user's documents and mappings; File rows the user or the user's tenant owns. A copy's File row in another tenant's dataset belongs to that tenant (`document_upload.go:249-254`) and stays as an unmapped row; U4's cleanup removes it | each document's own key |

On rows that violate I1, the same rule on all four paths:

- **Row predicate (U2).** Dataset delete (`crud.go:606-608`) and rebuild (`connector.go:333-337`): after deleting their
  own mappings, SELECT the file ids that still have a mapping (plain read, no locking clause), then delete the
  `knowledgebase` rows by the remaining ids. Not a `DELETE ... WHERE NOT EXISTS`: that form could take next-key locks on
  `file2document` (suspected, F14). `file` and `file2document` are outside the L18 rank (`locktest.go:66-68`). User
  delete needs no row change: it deletes mappings by `file_id` before File rows (`user_delete.go:932-936`).
- **Object predicate (U3).** `(kb, key)` is removed only when no remaining Document of that dataset names `key` (U0).
  Sites: `cleanupFileReferences` `:634`; user-delete document loop `:306-314`, excluding the documents being deleted. A
  query error keeps the object and logs. This also covers a LOCAL-linked document, whose `location` is the file's.
- **Scope of the claim.** On backends that key by logical bucket (MinIO in both modes `minio.go:93-111`, S3, GCS,
  memory) dataset delete only touches its own bucket and needs no predicate. **OSS shared-bucket mode is excluded** (§8).

## 4. Q3: existing linked documents (U4)

Explicit one-time repair, dry-run by default. It never removes or overwrites an object, with one exception:
`owner-gone` (`user_delete_keep_design.md`, L3). That state is a LOCAL non-folder File with no mapping whose tenant row
and creator user row are both missing: a deleted user's content that user delete kept for another user's document,
which has since been deleted. Its apply removes the object (kept, with a note, while another File row names the same
`(parent_id, location)`), the row and, when no File row names the parent folder any more, the folder's empty bucket.

**Snapshot.** One read of: all `knowledgebase` non-folder Files, their mappings and Documents, mappings whose File is
missing, the LOCAL non-folder Files with no mapping together with their tenant and creator rows (`owner-gone`), and an
object stat for every key the rules below consult. All states are decided from that snapshot, so
dry-run and apply report the same plan. Apply re-checks each pair's rows before writing; a changed pair is `stale` and
skipped.

**Owner of a File F.** The mapped Document O with `O.create_time <= F.create_time`.
- More than one such document: `owner-undecided`.
- Corroboration: if F's parent folder name matches exactly one current dataset X in the folder's tenant with
  `X.create_time <= F.create_time`, X must be O's dataset; otherwise `owner-undecided`. No match (renamed dataset,
  member-root folder) leaves the time rule standing. A dataset created after F that reuses the name is ignored.
- No such document: the owner is gone.

**S** = `(O.kb_id, O.location)` when the owner exists and that object exists; otherwise absent. `file.location` is
never used (file commit and sync rewrite it).

A pair (F, D) is sound when D is the owner and F has one mapping. Every other pair, with K = `D.location`, B = D's
dataset, takes the first matching state:

| # | State | Condition | Apply |
|---|---|---|---|
| 1 | `owner-undecided` | as above | none; reported |
| 2 | `colliding` | another Document of B names K; S present | copy S to a fresh key, set `D.location`, own File row; `reparse-required` |
| 3 | `colliding-source-lost` | another Document of B names K; S absent | none; reported |
| 4 | `adopted` | object at (B, K); S present; bytes equal | own File row |
| 5 | `adopted-differs` | object at (B, K); S present; bytes differ | own File row, key and content kept; reported as a version difference |
| 6 | `adopted-unverified` | object at (B, K); S absent | own File row; reported |
| 7 | `copied` | no object at (B, K); S present | copy S to K, own File row; D needs a parse |
| 8 | `source-lost` | no object at (B, K); S absent | none; reported with `owner-gone` when that is the cause |

"Own File row" is rows only: the mapping (F, D) is deleted and `addFileFromKB` writes D's own row.

Other rows:
- `dangling-mapping` (File row missing): mapping deleted, own File row written.
- `unmapped-file`: a `knowledgebase` row with `type != folder`, no mapping, and older than a threshold (1 hour; an
  upload's row is unmapped between `document_upload.go:261` and `:265`), or left unmapped by this run's own repoints.
  Row deleted. Folders, `system` and `skill_space` rows are never candidates.

`reparse-required` documents hold chunks built from another document's bytes. The repair lists them; the operator
re-parses through the normal run path. Open check: confirm that path clears old chunks (`StartParseDocuments`
`document_parse.go:121`; `resetDocumentTasks` `:528` refuses a RUNNING task). Command surface: a mode of
`cmd/ragflow_server.go` beside `--migrate` (flag pattern not verified).

Lab-only (U5): the exporter already refuses two selected documents sharing a File, with a count message
(`export.go:707-712`); it gets a message naming the File. A one-link File parented outside the selection (production
TCM Test on TCM's File) is re-parented by the importer's plan to the document's dataset folder. Open check: whether that
folder row is in the export or must be planned.

## 5. Q4: LOCAL sources

Unaffected in linking and reading: the LOCAL branch of `convertFiles` and the resolvers are unchanged. One LOCAL hazard
is fixed by U3: user delete removed `(doc.kb_id, doc.location)` for LOCAL-linked documents, which in a surviving dataset
can be another upload's blob.

## 6. Q5: pin table

Unit tier (SQLite + memory storage) unless marked. "Legacy" rows are inserted directly.

| # | Input × path | Asserts | Mutation that fails it |
|---|---|---|---|
| P1 | link, target holds its own object at the same key | new `location` differs; target's object unchanged; the three resolvers return the source's bytes | use `file.Location` as the target key |
| P2 | link, no collision | object in B; B's document maps to a File under B's folder; source File has one mapping | drop `Copy`; map to the source File |
| P3 | source object missing | no Document, no File row, `doc_num` unchanged | ignore `Copy`'s false |
| P4 | insert fails after copy | copied object removed | drop the compensation |
| P5 | File row fails after insert | Document gone, `doc_num` restored, object removed | drop the `rollbackAddFileFromKBError` call |
| P6 | File row fails and rollback fails (fault injected) | object and Document both present | remove the object unconditionally |
| P7 | source File has two mappings | no Document; `source-not-single-owner` | take `mappings[0]` |
| P8 | source File has no mapping | same | accept zero mappings |
| P9 | target is the owner's dataset | no new Document in it | remove the skip |
| P10 | virtual source (empty location) | Document and File row written; storage spy sees no `Copy` | copy unconditionally |
| P11 | connector-sourced source document | copy has the source's content hash and `source_type` `local` | drop the hash carry; carry `source_type` |
| P12 | replace mode on a dataset file | owner document remains | move the branch after the replace loop |
| P13 | LOCAL file link | no object copied; shared File row; two mappings | widen the predicate to all files |
| P14 | folder-typed / `skill_space` row passed to `convertFiles` | takes the existing path, no `Copy` | predicate `!= ""` |
| P15 | legacy remnant: one mapping to a later-created document, colliding object in its dataset | no copy, no Document | drop the create-time check |
| P16 | target holds a document naming key K with no object at K; linked name probes K | copy written at another key | drop the named-key reject |
| P17 | delete owner dataset, copy remains | copy reads; its File row and mapping present | revert U1 to the shared shape |
| P18 | delete target dataset | before: source File has one mapping, B's document maps under B's folder. After: one `knowledgebase` non-folder File row left; source reads | revert U1 to the shared shape (fails the mapping assert) |
| P19 | legacy shared row, dataset delete of B | A's File row survives; B's own unmapped File rows are gone (existing `rename_folder_test.go:298`) | delete without the mapped-id filter |
| P20 | legacy shared row, rebuild of B | A's File row survives | same, in `connector.go` |
| P21 | rebuild, own File row | the rebuilt document's File row is deleted | filter out every id |
| P22 | last-link delete, legacy: another document of B names the key | `(B, key)` present | remove the predicate in `cleanupFileReferences` |
| P23 | last-link delete, I1 row | object and File row gone | make the predicate always true |
| P24 | U0 query errors (fault injected) at document delete | object kept | treat the error as "not named" |
| P25 | user delete: the user's document in another tenant's surviving dataset, a remaining document names its key | that object present; the user's own copy's object removed | remove the predicate in `deleteExternalData` |
| P26 | repair: one fixture per state 1-8, `dangling-mapping`, `unmapped-file` (old row, fresh row, folder row, `skill_space` row); dry-run then apply | same plan both runs; rows per state; no object removed or overwritten; folder and fresh rows untouched | per state, swap the branch; drop the type or age filter |
| P27 | repair: renamed dataset, File under a member-root folder with the old name | pair is sound | require a folder-name match |
| P28 | repair: as P27, plus a new dataset reusing the old name with an object at the key | pair is sound; nothing copied | drop the `X.create_time <= F.create_time` filter |
| P29 | repair: two legacy documents of B name the same key from different sources, no object | both `colliding`, each on its own fresh key | evaluate `copied` before `colliding` |
| P30 | importer: one-link File parented outside the selection | imported pair satisfies I1 | drop the re-parent |
| P31 (integration, S3) | link into a dataset with no bucket | copy succeeds | remove the bucket ensure in `s3Base.Copy` |

P31 cannot run in the unit tier: MinIO and memory `Copy` create the bucket themselves. True link-versus-delete
concurrency is out of scope (§8).

## 7. Q6: units

| Unit | One job | Input | Output | Failure state | Depends on |
|---|---|---|---|---|---|
| U0 | answer "does another document of this dataset name this key" | dataset, key, excluded ids | bool | query error | none |
| US | `s3Base.Copy` ensures the destination bucket | buckets, keys | bool | bucket create fails → false | none |
| U1 | copy a dataset file into a target dataset | File, target | object, Document, own File row, mapping | the five states of §2 | U0 |
| U2 | row predicate at dataset delete and rebuild | document ids being deleted | only unmapped File rows deleted | transaction error (existing) | none |
| U3 | object predicate at document delete and user delete | dataset, key | object removed or kept | query error → kept, logged | U0 |
| U4 | repair existing rows | scope, apply flag | report per pair; rows and copies in apply mode | `owner-undecided`, `colliding-source-lost`, `source-lost`, `stale`, `reparse-required` | U0, U1 (copy step) |
| U5 | labdata export message, importer re-parent (lab-only) | export rows | I1-shaped import | refusal naming the File | none |

Upstream PRs: U0 + US + U1 (RC-146); U2 + U3 (RC-147, carries U0 if sent first). U4 and U5 stay in the lab.

## 8. Out of scope, with reach evidence

- **OSS shared-bucket mode, legacy rows.** OSS drops the logical bucket from the key (`oss.go:98-109`), so a legacy
  linked document's `(B, L)` is the owner's physical object; dataset delete removes it per document (`crud.go:546-563`)
  and U3's per-dataset query cannot see the other dataset. A cross-dataset check would need the storage layer to expose
  its mode. The lab runs MinIO (`docker/.env:413` has `STORAGE_IMPL=OSS` commented). On I1 rows OSS is safe by
  construction: upload and U1 probe the physical key (`s3base.go:185-186`), so keys are unique across datasets. Not
  tested.
- **Link racing target-dataset delete.** `InsertDocument` refuses a missing dataset (`document_crud.go:417-419`) and U1
  removes the copy, but `Copy` and `Put` create a missing bucket, so an empty bucket can remain. Upload has the same
  exposure. Same for the check-then-write probe.
- **File-commit drift (F11).** A commit rewrites `File.location` only (`file_commit.go:209-238`); document delete then
  removes a key that does not exist and the real blob leaks. Leak, not loss. U1 and U4 read the document's location and
  are unaffected.
- **A deleted user's LOCAL files linked into other tenants' datasets**: blobs and mappings go, the documents remain
  without a source (`user_delete.go:349-361`, `:935`). Removing them would put another tenant's RUNNING parse in the way
  of the delete (`lockDeletedTasks` `:693`); needs its own design and register entry.
- Moving dataset files in the file manager, `GetByFileID` ordering (moot under I1), the fire-and-forget link response,
  thumbnails, GCS bucket creation, and the Python production fork (`ragflow_p1`), which needs the same change in
  `_convert_files`.

## 9. Review r2 (sol, final round): binding changes (v1.2)

Review r2 (`design_review_r2.md`): SHIP WITH FIXES. The review cap is reached; these changes are binding on the
implementation and are checked in its code review, not by a third design round. They override the sections above
where they differ.

- **R1 (U1).** The sentence in §2 "clock skew can only turn a sound pair into a refusal" is wrong: a linking server
  running behind the uploading server can make a legacy link pass the time rule. Assumption stated: lab and production
  run each deployment on one host clock (not verified). U1 additionally refuses (`source-not-single-owner`) when another
  Document of the source's own dataset names the source's location (U0 on `(owner kb, owner location)`); this closes
  the wrong-bytes case whatever the clocks. Binding on the upstream RC-146 PR. Pin: P15 gains a variant with the
  remnant's `create_time` set before the File's.
- **R2 (U4).** `dangling-mapping` no longer writes a row directly: the pair goes through states 1-8 with S absent
  (`colliding-source-lost`, `adopted-unverified` or `source-lost`).
- **R3 (U4).** The owner's pair is sound whatever F's mapping count; only non-owner pairs move. F is never an
  `unmapped-file` candidate while its owner mapping exists. P26 gains a shared-File fixture asserting the owner's File
  row id and parent are unchanged.
- **R4 (U4).** New state `missing-document-mapping`: a mapping whose Document row is missing is deleted, then F is
  re-evaluated (it may become `unmapped-file`). P26 fixture.
- **R5 (U4).** Accepted as report-only: a member's same-name dataset can yield a false `owner-undecided`.
- **R6 (U4).** A pair with `K == ""` (virtual source) takes a rows-only branch (own File row, no object check); U0
  treats `""` as never named.
- **R7 (U5).** The importer does not re-parent: it writes the imported document's own File row (`addFileFromKB` shape,
  current `create_time`) and drops the foreign mapping, so U1 and U4 accept the result. P30 asserts U1 accepts the
  imported pair as a copy source. The §2 header line "imported rows obey it too" applies to rows written by the Python
  fork's own writers, not to this importer shape.
- **R8 (pins).** P17 also asserts the copy's own File row and its parent folder; P14 asserts the existing LOCAL path's
  Document and mapping (not only "no Copy"); P26 state-2 fixture has an object at (B, K) and a `stale` fixture is added;
  P24 gets a user-delete twin; P23's mutation is "always remove".
- **R9 (U4).** Apply runs only as a server mode with the app stopped (beside `--migrate`), and each copy re-checks that
  no object exists at the destination right before writing (`stale` otherwise). "Never overwrites" holds under both.
- **R10 (pre-existing, recorded).** Upload and web-upload key probes (`document_upload.go:88-95`, `:316-323`) do not
  reject keys named by another document; after U4 removes the legacy shape no such key exists. Not changed here.

Implementation order: U0, US, U1, U2, U3 (with R1, R8) may start; U4 apply after R2-R4, R6, R9; U5 after R7.

Operator decisions (2026-11-14): the three behaviour changes of §2 are accepted; implementation proceeds in stages
(U0-U3 first in a separate worktree; U4 dry-run reviewed by the operator before any apply).

Open question (2026-11-15, raised by the prod port): **a link does not carry the source document's per-document
overrides.**
- `convertFiles` calls `InsertDocument(ctx, doc, nil)` (`file2document.go:261`).
- `SnapshotDocumentConfig` (`dao/fork_profile.go:282`) then snapshots the target dataset's fork config with no
  override.
- The production fork behaves the same way: in TCM Test, a linked copy of Stux got the target's auto OCR in place of
  the operator's explicit `en` override and failed with `OCR_REVIEW_REQUIRED`.

Whether a link should carry overrides that describe the file (OCR language) while dataset-policy keys come from the
target is an operator decision. It needs a per-key split first. No lab change until it is decided.

**Operator decision (2026-11-15, relayed by the ragflow_p1 session, binding for lab and fork):**
- A linked copy carries the source document's `ocr_override` only (OCR language and scan policy: facts about the
  file).
- Every other key comes from the target dataset, as for an upload: the enrichment keys (enabled, VLM model, heading
  prefix), the `enable_vision_rag` and `enable_metadata` opt-outs, the compilation template group, and all snapshot
  keys.
- The copy's config is a deep copy, never a reference.

## 10. U6: carry the source's `ocr_override` on link (lab unit for the §9 decision)

v1.1 folds design review r1 (sol, `u6_design_review_r1.md`, SHIP WITH FIXES, findings 1-6 verified).

- **Site:** `linkDatasetFile` (`file2document.go:313`) → `copyDocumentToDataset`
  (`internal/service/document/document_upload.go:138`, whose only caller is `linkDatasetFile`). The latter calls
  `InsertDocument(ctx, doc, nil)` at `:178`. The Stux case of §9 maps here: a dataset document's file linked to
  another dataset. The §9 citation of `convertFiles :261` names the other link writer, which is out of scope (below).
- **Rule: what "the source's `ocr_override`" means.**
  - The source carries an override only when its stored `ocr_override` is an object whose normalised mode
    (`forksettings.ocrOverride`, `normalise.go:153-171`) is not `inherit`. The carried value is the stored object
    as it is, not normalised: the runtime resolver (`vision_sidecar/vendor/rag/utils/ocr_config.py:88-113`)
    normalises on read, so the copy resolves exactly as the source did.
  - An absent key, null, a non-object or an `inherit` object means the source had no override. Then nothing is
    carried, and the target's own `ocr_override`, if any, stands.
  - A carried object replaces the target's `ocr_override` whole: no field is merged from the target's.
  - This rule is sent to the ragflow_p1 session so that the fork port uses the same one.
- **Change:**
  - In `linkDatasetFile`, once the source is known and before the target loop, read the source document's fork
    config once (`ForkProfileDAO.GetDocumentConfig`, `dao.DB`, no lock).
  - Build `forkOverride = {"ocr_override": <stored object>}` under the rule above, else nil.
  - Pass it through `copyDocumentToDataset` to `InsertDocument`. `SnapshotDocumentConfig` → `UploadSnapshot`
    deep-copies the target's config and lays the override over it (`forksettings/create.go:35-44`), which is the
    upload path's own mechanism.
  - A read error stops the link for this file, as `datasetFileOwner` errors do: state `source-config-failed`,
    logged, and no object copied. The request itself does not fail; that matches the existing link loop
    (`file2document.go:315-322`).
- **Doc comments made true:** `InsertDocument` (`document_crud.go:389-391`, "nil on every path but the local upload")
  and `UploadSnapshot` (`forksettings/create.go:33-34`, "nil on every other path") name the link path too.
- **Input shapes, one pin each.** The target is a fork dataset unless stated.

  | # | Source document config | Target dataset config | Expected copy config |
  |---|---|---|---|
  | 1 | `ocr_override` explicit object | no `ocr_override` | target's, plus the source object |
  | 2 | `ocr_override` explicit object A | own `ocr_override` B | A whole, with no field from B |
  | 3 | partial object (only `{scan_policy: force}`, mode auto by normalisation) | fuller `ocr_override` B | the partial object whole (catches a nested merge) |
  | 4 | no `ocr_override` key | own `ocr_override` B | B (target unchanged) |
  | 5 | `ocr_override` null | own B | B |
  | 6 | `ocr_override` `{mode: inherit}` | own B | B |
  | 7 | `ocr_override` a non-object (string) | own B | B |
  | 8 | no `fork_document_config` row (non-fork source dataset, or a missing row) | own B | B |
  | 9 | explicit object | target is non-fork | no fork config row (`SnapshotDocumentConfig` returns nil without a profile) |
  | 10 | explicit object, and a non-OCR key (for example an enrichment key) that differs from the target's | target keys | only `ocr_override` from the source; the non-OCR key is the target's |
  | 11 | source config read fails | any | state `source-config-failed`, no object copied, no document |

  Deep copy, in memory: after the link, mutating the override map the caller built does not change the stored copy
  config.
- **Mutation checks:**
  - drop the override: pins 1-3 fail;
  - pass the whole source config: pin 10 fails;
  - merge nested fields: pin 3 fails;
  - carry null or inherit: pins 5 and 6 fail;
  - remove `deepCopy` from `UploadSnapshot`: the in-memory check fails.
- **Concurrency:** the target config is read under the profile lock inside the insert transaction, the source config
  without one. A concurrent PATCH of the source's override during a link gives either value; both satisfy §9.
- **Out of scope, with reasons:**
  - `convertFiles :261`, the file-manager (LOCAL) link writer: such a File has no single source document. One File
    can map to several documents with different overrides, and the decision speaks of "the source document".
    **Operator decision (2026-11-16, binding for lab and fork):** a document created by a file-manager (LOCAL) link
    takes the target dataset's OCR settings; nothing is carried from other documents of the same File. This is the
    lab's current behaviour, so no lab change is needed.
  - U4 repair creates no documents.
  - Linked documents created before U6 keep their config: the operator re-sets an override by PATCH, as was done for
    Stux in production. The lab has 0 such documents (U4 dry run: 116 sound pairs).
  - The U5 importer copies production's document config as it is.
  - Pre-existing, unchanged: a dataset apply (`DatasetConfigForDocument`, `apply_dataset.go:46-64`) replaces a
    document's `ocr_override` with the dataset's, for a carried override exactly as for one set by PATCH.
- **Review route:** one sol pass on the diff (TIER regular).

### Critical files for implementation

`internal/service/document/file2document.go`, `internal/service/document/document_upload.go`,
`internal/service/document/document_crud.go`, `internal/service/dataset/crud.go`, `internal/dao/connector.go`,
`internal/admin/user_delete.go`, `internal/dao/document.go`, `internal/storage/s3base.go`.
