# User delete keeps still-mapped Files: design v3 (2026-11-15)

Lab unit for the register gap recorded under RC-146/147 (2026-11-15): user delete removes a deleted user's Files even
when other users' surviving documents still map them. Design §8 of `design.md` named it out of scope ("needs its own
design"). Production has the same gap in its owned-tenant step (RC-152). Audit and design only; no code yet.

## Changes from v2

Review r2 (sol, final round, `user_delete_keep_review_r2.md`, SHIP WITH FIXES) is folded in. There is no third round.
Its wording findings R2-6 to R2-9 are written into the text below, and they bind the implementation.

- **R2-1:** pin K20 for commit items.
- **R2-2:** pin K21: tenant live, creator gone.
- **R2-3:** K17's fixture and mutant made exact.
- **R2-4:** L3 apply also removes the empty folder bucket.
- **R2-5:** the repair contract's exception is stated.
- **R2-6:** the reason for keeping legacy rows is corrected.
- **R2-7:** where L2's reads go.
- **R2-8:** the dangling-mapping cell is recorded.
- **R2-9:** the result count and the clock.
- The v2 change list said "K7 asserts the object"; the object is asserted in K1 and K10.

## Changes from v1

Review r1 (sol, `user_delete_keep_review_r1.md`, SHIP WITH FIXES; the reviewer downgraded Codex's BLOCKER on F2
because its case cannot occur in the `!ee` build) is folded in as follows.

- **F1:** commit items are no longer part of the rule; they go as today.
- **F2:** the `!ee` invariant is stated, and `owner-gone` also requires the creator's user row to be missing.
- **F3:** `owner-gone` is LOCAL-only, with precedence over `unmapped-file` stated.
- **F4:** the race text is corrected; L1 reads its set just before the object loop; K7 asserts the object.
- **F5:** L2 keeps the union of the load-time and in-transaction sets.
- **F6:** L0 selects `(file_id, document_id)` pairs.
- **F7:** the snapshot caveat is part of the recorded race.
- **F8:** the reason for keeping legacy `knowledgebase` rows is stated.
- **F9:** the folder-bucket wording is fixed.
- **F10:** the L3 snapshot additions and the scoped-run rule are stated.
- **F11:** the pin table is redone with one pin per cell and its gaps filled.

## Hard facts

- The read path of a document (`GetDocumentStorageAddress`, `service/document/document_crud.go:24-54`):
  - It follows the document's first File2Document to its File.
  - A LOCAL File (`source_type` `""` or `local`) answers `(file.parent_id, file.location)`.
  - With no mapping, or with a `knowledgebase` File, it answers `(doc.kb_id, doc.location)`. For a LOCAL-linked document
    that is the wrong bucket, so the read fails.
  - A survivor of a LOCAL File therefore needs its mapping, the File row, and the object at `(parent_id, location)`. The
    parent folder's row is not read.
- How another user's document comes to map a deleted user's File:
  - The link permission is file read (`file2document.go:111-120`, `:145-155`).
  - A File linked into a dataset is readable by that dataset's audience (`permission/database_source.go:367-372`).
  - So user Y can link user X's LOCAL File into Y's own dataset once X's File is linked into a team dataset Y can see.
- **`!ee` invariant:** a LOCAL non-folder File has `tenant_id` = `created_by` = the uploader.
  - The only writer is `UploadFile` (`service/file/file_upload.go:153-163`).
  - Its `tenant_id` is `TenantIDFromContext`, else the user id (`:31-34`).
  - In this tree `resolveUserAuthTenant` is the `!ee` stub returning `""` (`service/stub.go:81-83`).
  - An ee build can differ. L3's safety rests on this invariant plus a creator check that holds without it.
- What user delete does today (`admin/user_delete.go`):
  - **Load (`:262-271`):** every File with `created_by` = user, or `tenant_id` = owned tenant.
  - **Objects (`:402-417`):** every non-folder, non-`knowledgebase` File's object `(parent_id, location)` is removed.
  - **Folder buckets (`:418-436`):** `RemoveEmptyBucket` for each owned folder. It refuses a non-empty bucket
    (`storage/minio.go:412-437`) and logs a warning.
  - **Rows (`deleteDatabaseRows`):**
    - commits selected by author or by folder among `data.fileIDs` and dataset ids (`:920-927`);
    - their items deleted by `commit_id` (`:1016`) and by `file_id` (`:1019`);
    - mappings by `document_id` (`:985`) and by `file_id` (`:988`);
    - File rows by id (`:1025`).
  - **Order:** external data first, outside the transaction (`:96`), then one retried row transaction (`:102-112`).
- Impact (CodeGraph `callers`, confirmed by the review):
  - `loadUserDeletionData`: `deleteUserData` and `refusalData` (test).
  - `deleteExternalData`: `deleteUserData`.
  - `deleteDatabaseRows`: `deleteUserData`, `deleteRowsInTx` and `TestDeleteUserRowsFollowTheLockOrder`.
  - Readers of `data.files` and `data.fileIDs`: `:266-270`, `:311`, `:402`, `:418`, `:921`, `:988`, `:1019`, `:1025`,
    all in this file.
  - L18: `file` and `file2document` are outside the rank (`dao/locktest/locktest.go:23-31`).
  - Knowledge compile and fork rows are scoped by document or dataset, so they are unaffected.

## Rule

**A File of the deleted user is kept when a surviving document maps it.** A surviving document is a Document row that
exists and is not in `data.documentIDs`, so another user's document inside one of the user's deleting datasets is not a
survivor. A mapping whose Document row is missing does not keep a File.

For a kept File, the delete leaves three things in place:

- its object;
- its row;
- the surviving documents' mappings to it (the deleted documents' mappings still go by `document_id`).

Commit items go as today (F1). File history is the deleted user's authored data, and the read path does not use it.

The rule is the same for owned and joined Files, and for LOCAL and `knowledgebase` Files.

- For a legacy shared `knowledgebase` row (pre-U4), keeping the row does not change the survivor's read. That read uses
  `(doc.kb_id, doc.location)`.
- What keeping it does: U4 can still see the survivor's pair and decide it (for example `source-lost`,
  `colliding-source-lost`, `adopted-unverified` or `rows-only`, by the pair's state).
- U4 has no state for a document without a mapping (`linked_file_repair.go:42-57`), so deleting the row would hide the
  pair from the repair altogether. The source object goes with the deleted dataset's bucket either way (`:382`).

The kept row keeps its `tenant_id` and `created_by`. Its parent folder rows are deleted as today.

## Units

| Unit | One job | Input | Output | Failure state | Depends on |
|---|---|---|---|---|---|
| L0 | the set of kept Files | file ids, the deleting document ids, a DB handle | `map[fileID]struct{}` | query error → returned; the caller fails the delete | none |
| L1 | apply L0 to objects and folder buckets | L0, read just before the File object loop (`:402`) | kept objects untouched; a folder holding a kept File's object is skipped with an info log | L0 error → the delete fails before any File object is removed; document objects and dataset buckets removed before it stay removed, as on any later failure today (the retry is idempotent) | L0 |
| L2 | apply L0 to rows | the L1 set UNION L0 read again inside the row transaction | the `file_id` mapping removal (`:988`) and the File row removal (`:1025`) skip kept ids | L0 error → transaction error, retried as today | L0 |
| L3 | release LOCAL Files whose owner is gone, once nothing maps them | the repair mode | report; in apply mode the object and row removed | per entry, as the repair's existing `Result` | none |

**L0, the query.**

- It selects `(file2document.file_id, file2document.document_id)` from `file2document`, joined to `document` on
  `document.id`, where `file_id IN ?`. The `IN` list goes in chunks of 1000.
- In Go, pairs whose `document_id` is in the deleting set are dropped, and the remaining file ids are deduplicated.
- The read is plain, with no locking clause (L18 is unaffected).

**Where the reads go (R2-7).**

- L1's set is stored on `userDeletionData` (a field `keptFiles`), read in `deleteExternalData` just before the File
  object loop.
- The in-transaction L0 read runs in `deleteDatabaseRows` before the mapping removals at `:985` and `:988`. It is
  merged with `data.keptFiles`, so the direct test callers of `deleteDatabaseRows` (`user_delete_refusal_test.go:83`,
  `user_delete_lockorder_test.go:62`) get the in-transaction set alone when the field is empty.

**Why L2 takes the union (F5).** Take a File kept at L1 whose survivor is deleted before the transaction.

- `cleanupFileReferences` keeps a LOCAL row (`document_crud.go:624-625`), so the File has neither mapping nor survivor.
- An in-transaction set alone would then delete the row while its object stays: an object with no row, which no
  row-based release can find.
- With the union the row stays, and L3 releases row and object together.

**Remaining race (F4, F7), recorded and not fixed.**

- A link made after L1's read loses its object:
  - the link reloads the File and writes the mapping without any synchronization with user delete
    (`file2document.go:235-237`, `:268-271`);
  - the object loop then removes the object;
  - L2 keeps the row, and the survivor reads a missing object.
- Moving the object removal after the commit would not close it, for the same reason.
- Under REPEATABLE READ the in-transaction read sees the transaction's first snapshot (`:834`), while the `:988` DELETE
  is a current read. So the re-read narrows the window less than its position suggests.
- This is the link-versus-delete class of design §8. Closing it needs a lock that both the link and the delete take.

**L1, folder buckets (F9).** Today a kept-to-be File's object is removed first, so its folder bucket empties and is
removed. With L1 the bucket holds the kept object, and `RemoveEmptyBucket` would refuse it and log a warning. L1 skips
these parent ids instead, with one info line naming the folder and its kept-File count.

**Result message (R2-9).**

- The line `- Kept N files still linked by other users' documents.` counts the Files in the L2 set.
- Each kept File is logged at info level with its name and id. A File found by the in-transaction read also gets one
  surviving document id.
- A File kept only through L1's set (the K11 case) is logged as "kept; its linking document was deleted during the
  user delete; released by the repair's `owner-gone`".

**L3, `owner-gone` (repair mode, operator-run, dry run by default).** A kept File belongs to a deleted user. When its
last survivor is deleted, `cleanupFileReferences` keeps the LOCAL File by design, which leaves an ownerless object and
row.

Option (a) would release such a File at every site that removes a last mapping. That is four writers on hot paths:
document delete, dataset delete, connector rebuild and replace-mode unlink. (b) is chosen: a new repair state.

- **Predicate:** all of the following.
  - The File is a non-folder File with `source_type` `""` or `local`.
  - It has no `file2document` row.
  - Its `tenant_id` has no tenant row and its `created_by` has no user row. The second check is the one that holds
    without the `!ee` invariant.
  - It is at least `unmappedFileMinAge` old.
- **Precedence:** `unmapped-file` stays `knowledgebase`-only. The two states have disjoint `source_type` sets, so no
  File gets two entries.
- **Snapshot additions (F10):** load the LOCAL non-folder Files with no mapping, then their tenant ids and creator ids
  against the `tenant` and `user` tables, in the one snapshot.
- **Scoped runs:** a scoped run (`Datasets`) does not evaluate `owner-gone`, as it does not evaluate `unmapped-file`.
  Neither names a dataset.
- **Apply:**
  1. Stat the object `(parent_id, location)`.
  2. Remove it if present; a missing object is noted in the entry, not an error.
  3. Delete the row.
  4. If no File row names `parent_id` any more (the folder row went with the user), call
     `RemoveEmptyBucket(parent_id)`. A refusal or error is logged in the entry, not a failure (R2-4).
  - Each write re-reads the predicate first, and gives `stale` if it no longer holds.
  - App-stopped precondition as for the rest of the repair.
- **Repair contract exception (R2-5).** The repair mode is documented as "never removes or overwrites an object"
  (`linked_file_repair.go:35-40`, `design.md` §4). `owner-gone` is the one state that removes an object and a bucket:
  a deleted user's content that nothing maps. The implementation states this exception in the package comment and in
  `design.md` §4, in the same commit.
- **Dangling mappings (R2-8).** The predicate requires "no `file2document` row", while L0 ignores a mapping whose
  document is missing. So a LOCAL File whose only mapping is dangling is never released. No writer in this tree leaves
  such a mapping (dataset delete, connector rebuild and `cleanupFileReferences` all remove mappings with their
  documents, review r2). Loading LOCAL mappings into the snapshot to cover a state nothing creates is not done.
  Recorded here instead.
- **Clock (R2-9).** K13 and K16 set `LinkedFileRepairOptions.Now` to cross `unmappedFileMinAge`.

## Pins

Unit tier (SQLite plus the doubles in `user_delete_test.go`).

**Fixture X:**

- User-1 (deleted) owns tenant t1, which has folder P, LOCAL File F (`parent_id` P, `location` `f.pdf`) and LOCAL File
  G (`parent_id` P).
- User-2 owns tenant t2, which has dataset K2 and document D2 mapped to F.

| # | Input | Asserts | Mutation that fails it |
|---|---|---|---|
| K1 | X | F's row, the mapping F→D2 and the object `P/f.pdf` present; G's row and object gone; `GetDocumentStorageAddress(D2)` = `(P, f.pdf)` | drop the kept skip at `:988`, `:1025` or `:402` (three mutants) |
| K2 | user-1's File H mapped only by user-1's document D1 in user-1's dataset | H's row, object and mapping gone | build L0 without dropping the deleting documents' pairs |
| K3 | X, plus D1 (user-1) also mapped to F | D1 and its mapping gone; F kept for D2 | drop the `:985` removal (D1's mapping would remain) |
| K4 | user-2's document D3 inside user-1's deleting dataset, mapped to user-1's File J | J removed: D3 is deleted, not a survivor | define a survivor as `created_by != user` |
| K5 | X with D2's row deleted but its mapping left (dangling) | F and its object removed; the dangling mapping removed | drop the `JOIN document` |
| K6 | legacy `knowledgebase` row H2 of user-1's dataset document D4, also mapped by user-2's D5 | H2's row and the mapping to D5 kept; D4 gone | apply L0 to LOCAL Files only |
| K7 | X, folder P | no `RemoveEmptyBucket(P)` call; P's row gone | remove the L1 skip |
| K8 | X, L0 fails at L1's read (injected) | the delete returns an error; no File object removed; user row present | treat the error as "nothing kept" |
| K9 | X, L0 fails at the in-transaction read (injected) | the delete returns an error; user and F rows present | ignore the in-transaction error |
| K10 | X, a mapping D6 (user-2) → G inserted after L1's read and before the transaction (hook) | G's row and the mapping kept; G's object removed (the recorded race) | use L1's set alone in L2 |
| K11 | X, D2 deleted after L1's read and before the transaction (hook) | F's row and object both present | use the in-transaction set alone in L2 |
| K12 | X | the result details contain `Kept 1 files` | drop the line |
| K13 | X, then D2 deleted with `DeleteDocuments`; repair dry run, then apply, then dry run (`Now` past the age) | `owner-gone` for F; apply removes `P/f.pdf`, F's row and the empty bucket P; the second dry run reports nothing | drop the object removal; drop the row delete; drop the bucket removal |
| K14 | repair: an unmapped LOCAL File of a live tenant and live creator | not reported | drop the tenant and user checks |
| K15 | repair: tenant row missing, creator user row present | not reported | drop the user check |
| K16 | repair: `owner-gone` candidate younger than `unmappedFileMinAge` | not reported | drop the age filter |
| K17 | repair: an unmapped `knowledgebase` non-folder row H2, older than `unmappedFileMinAge`, whose tenant row and creator user row are both missing | reported once, as `unmapped-file` only | in the `owner-gone` evaluation, accept every `source_type` (the snapshot's LOCAL load widened to all non-folder Files): H2 then gets a second entry |
| K18 | repair: `owner-gone` with the object already missing | row deleted; the entry notes the missing object; no error | treat a missing object as an error |
| K19 | repair: scoped run with an `owner-gone` candidate | not reported | evaluate `owner-gone` in scoped runs |
| K20 | X, plus user-1's commit C with an item for F | C and its item gone; F kept | apply the kept skip at `:1019` as well, and keep commits that hold a kept File |
| K21 | repair: an unmapped old LOCAL File whose tenant row is live and whose creator user row is missing | not reported | drop the tenant check |
| K22 | repair: as K13, but another File row still has `parent_id` P | object and row removed; no `RemoveEmptyBucket(P)` call | call `RemoveEmptyBucket` unconditionally |

K10 and K11 run on SQLite through a GORM callback hook. A MySQL counterpart in `user_delete_mysql_integration_test.go`
(integration tag) is optional and not required for merge.

## Out of scope, with reach evidence

- **The link-versus-user-delete race:** see "Remaining race". It is the same class as design §8.
- **Production step 1:** registered as RC-152, owned by the ragflow_p1 session.
- **Permissions on a kept File:** `fileResource` still resolves the owner to `created_by` (`database_source.go:1245`),
  a user who no longer exists, so nobody gets owner access through it. The surviving document is read through its
  dataset's permission; `GetDocumentStorageAddress` does no permission check.
- **The ee build:** the `!ee` invariant may not hold there. L3's creator check keeps it safe, and a kept File whose
  creator is gone but whose tenant lives is not released (it leaks). That is recorded for the ee repository.
- **OSS shared-bucket mode:** the same exclusion as design §8.

## Upstream

L0-L2 are upstream-shaped: `user_delete.go` exists upstream in the same shape, and the RC-147 PR can carry them with
K1-K12 and K20. L3 extends the lab-only repair mode.

## Remaining risk after review r2

- **Link racing a user delete** (the object is lost after L1's read): pre-existing and recorded, the same class as
  design §8.
- **External data partly removed before a later failure:** pre-existing; the retry is idempotent.
- **ee build:** a kept File whose tenant is live and whose creator is gone leaks. Pre-existing, and it cannot happen in
  this tree.
- **MySQL snapshot behaviour** is not pinned on SQLite: the test tier's limit, pre-existing.
- The two items that were regression or new behaviour (R2-4 bucket leak, R2-5 contract exception) are closed in v3.

## v3.1 (implementation, after code review)

Code reviews r1 and r2 found that several File rows can name one object `(parent_id, location)`:

- `CreateCommit` stores content at `.objects/<sha256>` in the folder bucket (`file_commit.go:205-237`).
- `MoveFiles` lets a File of one creator sit in another creator's folder (`file_folder.go:559`, `:574`, `:787-819`).

The shared-address rule:

- **L1:** a File's object is not removed while any File row outside the delete names the same address, whatever its
  creator or tenant. Outside the delete means not in `data.files`, or kept, so one check covers both cases below. Such a
  File counts toward the folder-bucket skip, and a query error fails the delete.
  - another of the user's Files at the same address is kept (pin K24);
  - another creator's File is at the same address (pins K25, K26).
- **L3:** `owner-gone` apply keeps the object while any other File row names its address. It still deletes the row and
  notes "object shared with file <id>; kept" (pin K23).

Mutation records: `user_delete_keep_mutations.md`.
