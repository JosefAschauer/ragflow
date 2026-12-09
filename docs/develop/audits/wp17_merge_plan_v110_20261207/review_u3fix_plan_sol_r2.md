# Review r2 of the U3 fix plan (sol, 2026-12-09; round-2 cap)

Reviewer: codex gpt-6.2-sol (profile: default), Codex app binary 0.175.0, `-s read-only`, exit 0.
Scope: the r1->r2 diff of `inputs/u3/u3_fix_plan.md` only (`git diff f29770737 293b3264f`). Code at the merge
worktree `/home/jo/rf/ragflow_go-wp17`, read-only; after the run `git diff` there is empty and `git write-tree` is
still `3e38ece76`. No test, build or mutant was run. The invoking reviewer agent re-read every cited file:line;
one Codex verdict was downgraded (R5: WRONG/Medium -> GAP/Low) and Codex's REVISE became ACCEPT-WITH-FIXES, reasons
given below.

## Impact checked

- `initSkillsFolder` (CodeGraph `callers`, worktree index): `listFiles` (`internal/service/file/file_folder.go:95`),
  `TestInitSkillsFolderMergesDuplicates` (`file_move_test.go:536`), `TestDedupAndFolderMoveSerialiseOnTheRootOnMySQL`
  (`file_object_mysql_integration_test.go:371`). `listFiles` uses only the returned error. Both tests seed folder
  rows only and read the keeper from `Query`'s order, so the typed pick leaves them unchanged.
- `ensureSyncDocumentPostWrite` (CodeGraph): one caller, `Upsert`'s unchanged-hash branch (`sync_document.go:97`).
  The new `existing.Location` argument comes from that row's unlocked `GetByID` (`:93`). No new query.
- `content_hash` writers (literal `git grep`, non-test code): only `sync_document.go:169` (insert, sets location and
  NULL together), `:271` (publish, sets location and NULL together), `:295` (BeforePurge, NULL only) and `:326`
  (the fenced commit). The other hits are reads or response maps: `dao/document.go:495-511` builds the parse config
  from a `Take` (a read), and `document_upload.go:660-692` (`docToRawMap`) serialises a created document for the
  response. Neither is a `(NULL, L0)` source.

## Answers

### (a) R5: old-null against new-null
- UNIT: R5 / F6. VERDICT: GAP. Severity: Low. Codex rated it WRONG/Medium; downgraded because the gap is the stated
  scope and is pre-existing. VERIFIED.
- REASON: within one process the rule classifies every end state correctly. `lockDocumentParse` is a process-local
  `sync.Mutex` map (`document_parse.go:44-80`). `StartParseDocuments` takes it and holds it with `defer` across
  clear/BeforePurge, Publish, enqueue and AfterEnqueue (`:160-210`). The non-auto-parse update holds it across
  publish and commit (`sync_document.go:301-305`).
  Each attempt stages a fresh key (`syncDocumentStagedLocation`, `common.GenerateToken()`, `:530-537`), and the commit
  is fenced on that key (`:324-334`). So `(NULL, L0)` with L0 = the location of the committed H0 row means that no
  later publish has written: the row still names H0's object. The end states:

  | Intervening outcome (same process) | Re-read row | R5 |
  |---|---|---|
  | auto-parse refusal before BeforePurge, or BeforePurge fails | (H0, L0) | proceed (equal) |
  | BeforePurge NULLs, then the clear or Publish fails before its location write | (NULL, L0) | proceed: old-null, correct |
  | Publish wrote its staged key, then file row/metadata/enqueue/commit fails | (NULL, L1) | skip: new-null, correct |
  | non-auto-parse fails before its write / after its write | (H0, L0) / (NULL, L1) | proceed / skip |
  | successful update H1 | (H1, L1) | skip |
  | H0 -> H1 -> H0 committed | (H0, L2) | proceed, file row from the re-read (R2) |
  | H1 committed, then a later update NULLs it and fails before publish | (NULL, L1) | skip (content is H1) |
  | delete | no row | `ErrRecordNotFound`, as today |
  | delete, then re-insert: the insert publishes under the lock, unlocks, and re-locks in `StartParseDocuments` (`sync_document.go:165-193`) | (NULL, L') mid-flight | skip (moved location), correct |

  The plan's sentence "the skip's locked re-read sees only end states" is not literal even in one process: the
  insert path releases the lock between its publish and its enqueue. That state still has a moved location, so R5
  skips it correctly. Beyond that, the sentence holds only for one syncer process.
  Cross-process, a skip can re-read `(NULL, L0)` while another process sits between its BeforePurge and its Publish.
  That state cannot be told apart from old-null without a new query or lock. The skip then proceeds and can write its
  name, the L0 file row and metadata after the other process publishes. L32 already assumes one syncer process
  (`docs/develop/go_lab_rebase_prompt.md:2474-2476`). Today's skip writes unconditionally, so R5 makes nothing worse.
  The plan states the guarantee without that qualifier.
- Side note (pre-existing, already in L32 `:2464-2466`): the clear can fail after BeforePurge but before the task
  delete. The superseded task row then stays, and the old-null skip proceeds without enqueueing (`task != nil`,
  `sync_document.go:461-466`).
- EVIDENCE: as cited.
- SCOPE: R5's text and the L32 skip-path sentence in the D unit. Qualify the claim with "within one syncer process
  (L32's assumption)", and say that the insert path's unlocked gap carries a moved location. Name cross-process `(NULL, L0)` as covered by that recorded assumption. No code change.

### (b) initSkillsFolder typed pick
- UNIT: F5 (R1 r2). VERDICT: OK. VERIFIED.
- REASON: the early return on a non-empty `Query` result stays (`file_folder.go:189-200`), so lone-entry suppression
  (RC-601) is unchanged. The pick changes only which IDs reach `MergeDuplicateFolders`, plus whether it is called at
  all: with fewer than two folders there is no call, and so no `LogDedupResult` line. Both existing tests see the
  same keeper and duplicates. Two details belong in the implementer brief, not in a plan change:
  - the `common.Warn("Found duplicate folders ...")` line (`:191-192`) should move under the two-or-more-folders
    condition, otherwise it fires for a file plus a folder that are not merged;
  - its `duplicates` count should be the folder count.
- SCOPE: F5 brief wording only.

### (c) Pins against their mutants
- UNIT: F5 RC-594 pin, second cell. VERDICT: GAP. Severity: Low. VERIFIED.
  REASON: "with the file listed first" cannot be arranged, because `FileDAO.Query` has no ORDER BY
  (`internal/dao/file.go:457-472`). If the DB returns a folder first, the "drop the typed pick" mutant keeps a folder
  as keeper. The file dup is then skipped as a mismatch (`file_object.go:333-336`), the folders merge, and the mutant
  survives. SCOPE: the cell asserts `Query`'s order as a precondition, as the existing tests already read it
  (`file_move_test.go`, `file_object_mysql_integration_test.go:351-355`). If the fixture cannot put the file first,
  it fails rather than passing.
- UNIT: F6 metadata assertions. VERDICT: GAP. Severity: Low. VERIFIED.
  REASON: the "else drop the metadata assertion and say so" fallback is unnecessary. The package already has an
  observing engine fixture (`metadataDocEngine` with `NewMetadataServiceForTest` and the memory lease,
  `metadata_lock_test.go:74-88`). Without the assertion, R6's "F6 settles the skip path's stale writes" covers
  metadata without a pin. SCOPE: remove the fallback and require the engine plus a stored-value assertion in the
  different-hash and new-null cells.
- UNIT: F6 different-hash cell, "no parse started". VERDICT: GAP. Severity: Low. VERIFIED (Codex).
  REASON: case 1 passes the same `autoParse` to both attempts (`sync_document_test.go:1110-1112`). With auto-parse
  the change enqueues its own task, so under the drop-the-re-check mutant the skip still sees `task != nil` and starts
  nothing. The assertion is vacuous there; the cell is killed by the rename alone. SCOPE: drop the "no parse started"
  claim from that cell, or build it as an auto-parse skip over a non-auto-parse change on a task-less fixture.
- UNIT: F6 new-null, old-null and R2 pins. VERDICT: OK. VERIFIED.
  - new-null: hook sets NULL plus a moved location; the NULL-as-equal mutant renames → red.
  - old-null: hook sets NULL at L0 and deletes the task; the skip-every-NULL mutant neither renames nor enqueues → red.
  - R2: the one-shot query hook (`:1117-1123`) can run H1 and then H0 synchronously after the skip's unlocked
    `GetByID`. The inner upserts do not re-fire it, because `DocumentID` is cleared first. Each inner update stages a
    fresh key. The final hash equals H0, so R5 proceeds. The stale-row mutant writes L0 into the file row
    (`updateSyncDocumentFile` writes `doc.Location`, `:491-500`). The file row then differs from the document's L2,
    and `assertCommitted` fails → red. The pin should assert that equality directly, not rely on L0's removal.
- UNIT: F2 / F3 pins. VERDICT: OK. VERIFIED. `progressTerminalStatus` maps FAIL/CANCEL/DONE to
  FAILED/STOPPED/COMPLETED (`progress_kv.go:52-63`). Separate run-log and snapshot assertions each fail under their
  mutants. F5 container pin (`parent_id`): OK.

### (d) R6 narrowing
- UNIT: D / R6. VERDICT: GAP. Severity: Low. VERIFIED.
- REASON: the two scenarios that R6 keeps open are accurate:
  - the same-hash metadata-only change;
  - the overtaken ack: the lab returns Skipped (`sync_document.go:324-334`), the tag expects "changed before"
    (`43ee1ef65:sync_document_test.go:302-322`).

  "The lab covers [metadata across revisions] already" holds only in one process. The tag test runs two
  `DocumentService` instances in one process (`:351-426`), and those share the lab's package-level lock map. The tag
  itself serialised with a MySQL session lock (`43ee1ef65:sync_document.go:83`, `acquireSyncDocumentLock`), which is
  cross-process. Across two syncer processes the following happens:
  1. A publishes L1 and has not yet written its metadata.
  2. B publishes, writes metadata and commits L2.
  3. A writes its metadata, and A's commit then answers Skipped.

  B's source ends up paired with A's metadata. This is pre-existing (L32 `:2474-2476`).
- SCOPE: the L36 text in the D unit. Qualify "covers it" with "within one syncer process (L32's assumption)", or name
  cross-process publish ordering as the open part. The item stays open either way, as r2 already says.

## Remaining risk

| Item | Regression or pre-existing |
|---|---|
| Cross-process `(NULL, L0)` mid-flight state read as old-null by the skip | pre-existing (today the skip writes unconditionally); recorded under L32's one-syncer assumption |
| Cross-process publish-vs-publish metadata ordering | pre-existing (upstream's MySQL lock deleted in review r1) |
| Same-hash metadata-only ordering; overtaken ack Skipped vs error | pre-existing, stay open in L36 |
| Old-null with the superseded task row left: no enqueue | pre-existing (L32 `:2464-2466`) |
| After the skip unlocks and before its task check and `StartParseDocuments` (`sync_document.go:452-467`), another attempt can act | pre-existing, not touched by F6 |
| Lone `skills` entry suppresses the folder | pre-existing, RC-601 (C) |
| F5 second cell order-dependent; F6 metadata fallback; vacuous "no parse" claim | plan pin-spec gaps; a test that passes vacuously, not a production regression |

None of the gaps needs a production design change, a new lock or a new query. All are plan text or pin-spec
corrections that the implementer brief can carry, so Codex's REVISE is downgraded.

VERDICT: ACCEPT-WITH-FIXES
