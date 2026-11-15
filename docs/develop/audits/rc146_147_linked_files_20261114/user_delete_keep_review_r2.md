Reviewer: codex gpt-6.1-sol (profile: default)

# Review r2 (final): user_delete_keep_design.md v2 (f5a560e30)

Codex verdict: SHIP WITH FIXES. It found F11 still open (three pin gaps). I checked each of its findings against the code and confirmed all three. I added R2-4 to R2-9 from my own check. `git status --short` after the Codex run shows only the untracked files that were already there; Codex left the tree untouched.

## Impact checked
- codegraph callers (my run, and Codex's callers and impact):
  - loadUserDeletionData: deleteUserData (user_delete.go:72) and refusalData (user_delete_refusal_test.go:58).
  - deleteExternalData: deleteUserData (:96).
  - deleteDatabaseRows: deleteUserData (:109), user_delete_refusal_test.go:83 and user_delete_lockorder_test.go:62.
  - cleanupFileReferences: deleteDocumentFull (document_crud.go:324) and tests.
  - loadRepairSnapshot: planLinkedFileRepair (:205).
  - planLinkedFileRepair: RepairLinkedFiles (:172) and tests.
  - applyRepairEntry: applyLinkedFileRepair (:289).
  - RepairLinkedFiles: tests, and the repair CLI per Codex's impact run.
- UploadFile callers: only FileHandler.UploadFile (handler/file.go:294), behind the auth middleware. The middleware's tenant is set through setAuthIdentity (handler/auth.go:225) from ResolveAccessToken or ResolveAPIToken. Both go through resolveUserAuthTenant (service/user.go:537, :798), which is the `!ee` stub returning "" (service/stub.go:81-83). So the `!ee` invariant (LOCAL tenant_id = created_by = uploader) holds for UploadFile.
  - The `entity.File{` literal sweep also found forkquery/labdata/importer.go:771 and dao/file.go:221/410/623/666. I did not check their source_type, so the "only writer" claim is unverified for them.
  - This does not block anything: the creator check holds without the invariant.
- RemoveEmptyBucket callers: user_delete.go:430 and file_delete.go:227 only. This is the evidence for R2-4.
- Mapping and document removal sites: dataset/crud.go:604/617 and dao/connector.go:330/365 each remove the mappings together with the documents. cleanupFileReferences removes them by document id. So in this tree no writer leaves a dangling mapping on a LOCAL File (relevant to R2-8).

## F1-F11 closure
| F | Status | Reason |
|---|---|---|
| F1 | CLOSED (decision) | design:74 picks option (a), and the code matches it (user_delete.go:920-927, :1016-1022). Its pin is missing (F11/R2-1). |
| F2 | CLOSED | The invariant is stated at :37-41, and the creator check is in the predicate at :138. The wording at :193-195 now matches database_source.go:1246-1251. |
| F3 | CLOSED | owner-gone is LOCAL-only (:136), and the two states have disjoint source_type sets (:141). This matches the knowledgebase-only snapshot at linked_file_repair.go:330. |
| F4 | CLOSED | L1's read now sits just before the object loop (:91), the race text is correct (:111-119), and K10 asserts the object. Wording slip: the change list says "K7 asserts the object", but the object is asserted in K10 and K1; K7 asserts the bucket call. |
| F5 | CLOSED | L2 takes the union (:92, :102-107), and K11 covers it. |
| F6 | CLOSED | :97-100. |
| F7 | CLOSED | :117-118. |
| F8 | CLOSED, with a wording error (R2-6) | |
| F9 | CLOSED | :121-123. |
| F10 | CLOSED | :143-146. |
| F11 | OPEN (partial) | R2-1, R2-2, R2-3. |

## Findings
| # | UNIT | VERDICT | REASON | EVIDENCE | SCOPE | Status |
|---|---|---|---|---|---|---|
| R2-1 | Pins / F1 | FIX | Commit items have no pin. A mutant that also applies the kept skip at :1019 passes every K pin. r1 required a pin for whichever option was chosen. | design:74, :164-184; user_delete.go:1016, :1019 | Add one pin: a commit of user-1 holding an item for F. After the delete the commit and the item are gone, and F is kept. | VERIFIED (Codex + me) |
| R2-2 | Pins / L3 tenant check | FIX | No pin kills "drop the tenant check" alone. K14 kills only the mutant that drops both checks. K15 has a live creator, so it pins the user check only. The missing cell is: tenant row live, creator user row missing. | design:138-140, :179-180 | Add a K pin for that cell, asserting it is not reported. | VERIFIED (Codex + me) |
| R2-3 | Pins / K17 | FIX | K17's fixture says only "deleted tenant". If the creator's user row is live, or H2 is younger than the age gate, the "drop the source_type filter" mutant still produces no owner-gone entry. Also, the LOCAL-only load at design:143 is a second source_type filter; the mutant must drop both, or name the one that admits H2. | design:136-144, :182; linked_file_repair.go:273, :330 | Make H2 old, with both its tenant and creator rows missing. Name a mutant that admits it. | VERIFIED (Codex + me) |
| R2-4 | L1 + L3, folder bucket | FIX | L1 skips RemoveEmptyBucket(P), and P's row is deleted at :1025. L3 apply removes only the object and the File row. Nothing ever removes bucket P afterwards, so it leaks as an empty bucket no row can find. Today P is removed during the user delete. This is a small regression against today. | design:121-123, :147-151; user_delete.go:418-436; RemoveEmptyBucket callers (Impact) | L3 apply: after removing the object, call RemoveEmptyBucket(parent_id) when the parent folder row is missing; a refusal is logged, not an error. K13 asserts the bucket is gone. | VERIFIED |
| R2-5 | L3 vs repair contract | FIX | The repair mode's stated contract is "never removes or overwrites an object". owner-gone apply removes one, and v2 does not amend that contract. r1 missed this. It was already in v1, so it is not a v2 regression. | design.md:157; linked_file_repair.go:38-40; design:148-149 | State the exception in the design. The implementation updates design.md §repair and the package comment. | VERIFIED |
| R2-6 | Rule / F8 wording | NIT | Two errors in the F8 text. (a) U4 has no state for a document without a mapping: the snapshot is built from mappings (linked_file_repair.go:325-395) and the states are listed at :42-57. So deleting H2 means U4 does not report the pair at all; it does not report it "with less information". (b) Besides source-lost and colliding-source-lost, the owner-gone pair can also come out as adopted-unverified (an object at the survivor's key) or rows-only (empty key). | classifyRepairPair :133-157; decideRepairOwners :397-425 | Wording only. The conclusion (keep H2) gets stronger. | VERIFIED |
| R2-7 | L2 placement | NIT | The in-transaction L0 read must run before the :985/:988 deletes. After :988 the read cannot see the survivors' mappings. The design does not state the position. It also does not say where L1's set lives for the direct deleteDatabaseRows callers in tests (refusal_test:83, lockorder_test:62). | user_delete.go:985-988; design:92 | Text: "read before :985; L1's set is carried on userDeletionData (empty in direct test callers)". | VERIFIED |
| R2-8 | L3 predicate vs L0 | NIT | The two rules disagree on a mapping whose Document row is missing. L0 ignores it (design:66, K5). owner-gone requires "no file2document row". The snapshot loads mappings only for knowledgebase Files and for missing Files (linked_file_repair.go:330-346), so a LOCAL File whose only mapping is dangling is never released. No current writer produces one (see Impact), so this cannot happen today. | design:137; linked_file_repair.go:330-346 | Either restate the predicate as "no mapping to an existing document", or record why not. | VERIFIED (not reachable today) |
| R2-9 | Result and log under the union / K13 clock | NIT | A File kept only through L1's set (the K11 case) has no surviving document at transaction time. "Kept N files still linked…" and "one surviving document id" are undefined for it. K13 and K16 need opts.Now to cross unmappedFileMinAge; the design does not say how. | design:125-126, :176-178; linked_file_repair.go:73 | Text: name the set the count and the log use. The pins set opts.Now. | VERIFIED |

Checked and clean:
- L1 placement: any error happens before a File object is removed. As the design states, the document objects and dataset buckets removed before it stay removed (user_delete.go:340-386).
- Stale re-check in apply: objects go before the row, so a row-delete failure leaves a row without its object, which a rerun handles (K18). With the app-stopped precondition (refuseWhileTasksRun :183-197), and with the owner gone, nobody can re-link the File between the two writes.
- Precedence: the two states have disjoint source_type sets, so no File gets two entries.
- Scoped-run rule: it matches the existing unmapped-file gate (:265).
- Pins K1-K16, K18 and K19: each named mutant fails its pin (Codex's table, which I checked against the fixture).

## Verified clean
- The `!ee` invariant, traced from UploadFile through the auth middleware to the stub.
- The permission statement at design:193-195 matches database_source.go:1246-1251.
- The read path (document_crud.go:24-54) matches the hard facts at design:26-31.
- cleanupFileReferences keeps LOCAL rows (document_crud.go:624-626), which is the basis of the union argument.
- The user and tenant rows are hard-deleted (user_delete.go:1180, :1203), so the "row missing" predicate can become true.

## Tests touched
None. This was a read-only design review; no tests or mutants were run.

## Remaining risk
- Link-versus-user-delete race (an object is lost after L1's read): pre-existing, recorded, the same class as design §8.
- External data partly removed before a later failure: pre-existing, and the retry is idempotent.
- ee build: a kept File with a live tenant and a gone creator leaks. Not reachable in this tree; recorded for the ee repository.
- Empty folder bucket P leaks after the L3 release (R2-4): a regression introduced by this design unless fixed. Low cost.
- owner-gone overrides the repair's no-object-removal contract (R2-5): a new behaviour that needs a documented exception.
- MySQL snapshot behaviour is not pinned; the SQLite hooks do not prove it: pre-existing test-tier limit, and the MySQL counterpart is optional.

## Verdict
SHIP WITH FIXES. These are text and pin-table edits in v3, with no structural change:
- R2-1 to R2-3: pins;
- R2-4: the L3 apply step and K13;
- R2-5: the contract exception.

R2-6 to R2-9 are wording. Under the two-round cap, these can be carried as binding on the implementation instead of a third review round.
