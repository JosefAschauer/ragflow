Reviewer: codex gpt-6.1-sol (profile: default)
TIER: regular, round 2 of 2 (final). Codex exit 0. Tree untouched: `git status --short` shows only the 7 untracked entries present at start. Raw Codex output: /tmp/claude-1000/-home-jo-rf-ragflow-go/d17595e5-cd67-4759-9ae0-88f880357782/scratchpad/codex_r2.out. I re-read every Codex finding against the code: crud.go:598-622, document_crud.go:24-56, :315-326, :578-645, document_upload.go:312-325, importer.go:660-700, columns.go:157,271. One severity was downgraded for the lab (Codex A, High -> Low). Findings marked [own] come from my verification pass.

## Impact checked (codegraph CLI, run by me; Codex ran explore/callers/node on the same set)
- convertFiles -> LinkToDatasets :168, plus fork_snapshot_test :225. getAllInnermostFileIDs (file2document.go:290-308) expands folders, so only non-folder leaves reach the branch.
- DocumentService.addFileFromKB (5 callers): UploadLocal :112, UploadEmpty :170, UploadWeb :337, insertSyncDocument sync_document.go:170, updateSyncDocumentFile :456.
- FileDAO.addFileFromKB -> InitDatasetDocs dao/file.go:590.
- InsertDocument (9 callers): UploadLocal :103, UploadEmpty :166, UploadWeb :329, insertSyncDocument :162, convertFiles file2document.go:268, plus 4 tests.
- updateSyncDocumentFile -> updateSyncDocument :261, ensureSyncDocumentPostWrite :420.
- FileDAO.UpdateByID (6 callers): UpdateSpace, moveEntryRecursive, MoveFiles, updateSyncDocumentFile, applyDocumentRename, initSkillsFolder. None writes create_time.
- s3Base.Copy -> Move :346; interface types.go:103.
- UpdateCreateDateAndTime and DocumentDAO.Update (Save): 0 callers.
- Read directly: entity/base.go BeforeCreate/BeforeUpdate; labdata columns.go:157-158,271 (imports keep the exported create_time); crud.go:598-622; document_crud.go:24-56, :578-645; file_commit.go:195-240; entity/file_commit.go:51.

## Q1: F1-F14
| F | VERDICT | Note |
|---|---|---|
| F1 | RESOLVED for single-clock deployments (caveat R1) | The create-time check closes the remnant scenario on a single clock. The sentence about clock skew is wrong (R1). |
| F2 | RESOLVED | U0 reject; P16 bites. Upload and web upload still probe the object only (pre-existing, R10). |
| F3 | RESOLVED | Put ensures the bucket after `resolve` (s3base.go:101-111), so the same ensure in Copy is safe in OSS shared mode and through Move. |
| F4 | RESOLVED | Restricted to type != folder, knowledgebase, with a 1 h age threshold; no object is removed. The "left unmapped by this run" clause interacts with R3. |
| F5 | NOT RESOLVED | dangling-mapping bypasses the table (R2); a mapping whose Document is missing has no state (R4); empty key (R6). The eight-row precedence is otherwise exhaustive. |
| F6 | RESOLVED | |
| F7 | RESOLVED (caveat R5, Low) | |
| F8 | RESOLVED | The exclusion is stated with evidence. |
| F9 | NOT RESOLVED (Low, non-blocking) | The design claims every listed mutation fails its cell; P14 and P17 do not (R8). |
| F10 | RESOLVED | |
| F11 | RESOLVED (deferred by decision, not fixed) | |
| F12 | RESOLVED | |
| F13 | RESOLVED | |
| F14 | RESOLVED | |

## Q2: create_time owner rule
Every writer of knowledgebase non-folder Files inserts the Document before the File:
- upload :103/:112, empty upload :166/:170, web upload :329/:337;
- sync insert :162/:170;
- sync update with no mapping :456 (the existing, older Document gets a new File);
- InitDatasetDocs (existing Documents, then new Files).

No writer updates create_time later:
- updateSyncDocumentFile writes name, location, size and type only (:469-474);
- updateSyncDocument's UpdateByID map has no create_time (:247-255);
- BeforeUpdate touches update_* only (base.go:102-121);
- UpdateCreateDateAndTime and DocumentDAO.Update have 0 callers.

The labdata importer keeps the exported create_time, which breaks U5 (R7).

## Findings (UNIT | VERDICT | REASON | EVIDENCE | SCOPE)

R1 [Codex A, downgraded High -> Low] U1/U4 | FIX (wording + assumption)
- REASON: "Clock skew can only turn a sound pair into a refusal" (design.md:106) is wrong in direction. A linking server whose clock runs behind the server that wrote the File gives the link create_time <= F.create_time. With the owner gone, that remnant passes U1 and is copied from (B, L). An equal-millisecond tie needs a link within 1 ms of the File insert, and the File id only reaches the caller after the upload returns, so a tie is not practical.
- Why Low for the lab: the lab and prod are assumed to run on one host clock (NOT verified in this session). Upstream multi-replica API servers break that assumption, and §7 sends U1 upstream. Status: wording error VERIFIED; exposure SUSPECTED.
- EVIDENCE: design.md:102-106; base.go:38-40.
- SCOPE: state the single-clock assumption and correct the sentence. Optionally, in U1, refuse when another Document of the source's own dataset names its location (U0 on (kb, location)); this closes the wrong-bytes case regardless of clocks.

R2 [Codex C1 + own; High for U4] U4 dangling-mapping | FIX
- REASON: the action unconditionally writes the document's own File row (design.md:191) with no object or collision check.
- This is the RC-147 shape itself: deleting the owner dataset hard-deletes File rows by id while other datasets' mappings remain (crud.go:604-610).
- Today D's reads fail (document_crud.go:37-40). After the repair they resolve to (B, K) (:51-54). If another B document's upload sits at K, D silently reads those bytes, in I1 shape and unreported.
- SCOPE: route dangling mappings through states 2/3/6/8 with S absent: colliding-source-lost, adopted-unverified or source-lost.
- Status: VERIFIED.

R3 [own; Medium; regression v1.1] U4 sound-pair definition | FIX
- REASON: "sound when D is the owner and F has one mapping" (design.md:174), evaluated on the snapshot, makes the owner pair of a shared File non-sound. It takes state 4, `adopted`: its mapping is dropped and addFileFromKB writes a new row. F, now unmapped by this run's repoints, is then deleted (:193).
- Result: the owner's original File row, with its id and parent, is replaced for no gain. VERIFIED from the design text.
- Its file_commit_item rows (entity/file_commit.go:51) would be orphaned. SUSPECTED: file_commit.go:195-240 has no source_type filter, but I did not check how change.FileID is admitted.
- EVIDENCE: design.md:174,188,193.
- SCOPE: the owner pair is sound regardless of mapping count; only non-owner pairs move. Add a cell to P26.

R4 [Codex C2; Medium; pre-existing shape] U4 | FIX
- REASON: a mapping whose Document is missing has no state. It arises when cleanupFileReferences fails after the Document row was deleted (document_crud.go:319-325, :599-603). It also keeps F out of `unmapped-file`.
- SCOPE: add a `missing-document-mapping` state: delete the mapping, then re-evaluate F.
- Status: VERIFIED (deleteDocRecordWithCounters at :319, then cleanupFileReferences at :323, which returns on a mapping-delete error).

R5 [own; Low] U4 corroboration
- REASON: a member who owns a dataset with the same name in their own tenant has one folder shared by both datasets under the member root (ensureKBFolder by kb name under GetRootFolder(userID)). The corroboration then names the wrong X and reports a false `owner-undecided`. Report only, no data change.
- EVIDENCE: design.md:166-168; document_upload.go:47 (ensureKBFolder with userID); dao/file.go:212-216.
- SCOPE: note it, or restrict X to datasets the folder's documents belong to.
- Status: SUSPECTED (shape inferred from code, not reproduced).

R6 [own; Low] U4 empty key
- REASON: a legacy link of a virtual source has K == "". U1 handles it "rows only", but U4 has no such branch, so these pairs land in colliding-source-lost or source-lost (another empty document of B "names" "") and are never repaired. Report only.
- EVIDENCE: design.md:113, :177-186; UploadEmptyDocument writes location "" (document_upload.go:165, newDatasetDocument called with an empty location argument).
- SCOPE: add a rows-only branch for K == "" and exclude "" from U0.
- Status: VERIFIED against the design text.

R7 [Codex B + own; Medium; regression v1.1] U5 vs U1/U4
- REASON: the importer keeps the exported create_time (columns.go:157-158, :271). Re-parenting TCM's File under the TCM Test folder leaves doc.create_time > F.create_time.
- Consequences:
  - U1 refuses the imported File as a source;
  - U4 classifies it owner-gone, then `adopted-unverified` or `source-lost`, depending on whether the importer placed an object at (B, K), which I did not check;
  - P30 asserts I1, which says nothing about time, so P30 passes while U1 and U4 disagree;
  - design.md:10, "imported rows obey it too", is false for this shape.
- SCOPE: U5 writes the document's own File row instead of re-parenting (fresh create_time), or the plan states that U4 runs after import. P30 asserts U1 accepts the imported pair as a source.
- Status: VERIFIED. importer.go:674-692 creates Files from mapFile, which preserves the time.

R8 [Codex D + own; Low] pin table
- P17: the mutation "copy the object but map to the source File" survives P17. P2 and P18 kill it. Add an own-File/parent assert or move the mutation.
- P14: the cell is unreachable in production (folders are expanded). Under the `!= ""` mutation a folder row has zero mappings, giving source-not-single-owner and no Copy either. "No Copy" does not bite; assert the existing-path Document and mapping instead.
- P26:
  - the state-2 fixture must carry an object at (B, K), otherwise swapping in `adopted` first survives;
  - there is no cell for `stale`.
- P24 covers the document-delete site only; the user-delete query error is unpinned.
- P23: "make the predicate always true" depends on polarity. Name the mutation as "always remove".
- EVIDENCE: design.md:231, :234, :240-243; file2document.go:290-308.
- Status: VERIFIED by reading the pin text against the code paths. No mutation was run.

R9 [own; Medium; regression v1.1 claim] U4 apply overwrite window
- REASON: apply re-checks rows, not objects (design.md:160-162). States 7 (copy S to K) and 2 (fresh-key probe) copy after the snapshot. An upload that lands at (B, K) in between is overwritten, because the upload probe tests object existence only (document_upload.go:88-93) and CopyObject overwrites. That contradicts "never overwrites" (:157).
- SCOPE: re-stat the destination immediately before each copy and mark the pair `stale` if an object appeared, or require the app to be stopped (a mode beside --migrate).
- Status: VERIFIED (logic). Not reproduced.

R10 [Codex; pre-existing] upload and web upload
- The probes (document_upload.go:88-95, :316-323) lack the U0 named-key reject, so they can fill a key that a legacy document names. Outside U1. U4 removes the legacy shape.
- Status: VERIFIED.

U1 predicate `== "knowledgebase"` and U0 reach: no gap found.
- Non-folder writers write "" or knowledgebase.
- system and skill_space are folders.
- U3 is keyed on file.location in the deleted document's kb (document_crud.go:629-636). That matches the design; F11 drift is deferred.

## Remaining risks (round 2 end)
| Risk | Regression / pre-existing | Blocks |
|---|---|---|
| R1 clock-skew wording / single-clock assumption | regression (v1.1 sentence) | no for the lab; binding on the upstream RC-146 PR |
| R2 dangling-mapping writes I1 rows over colliding bytes | pre-existing data shape; v1.1 action makes it silent | blocks U4 apply only |
| R3 owner pair of a shared File replaced and deleted | regression v1.1 | blocks U4 apply only |
| R4 missing-Document mapping has no state | pre-existing | blocks U4 apply only (state needed) |
| R5 false owner-undecided | regression v1.1 (report only) | no |
| R6 empty key never repaired | regression v1.1 (report only) | no |
| R7 U5 vs create-time rule | regression v1.1 | blocks U5 only |
| R8 pin gaps | regression v1.1 table | no; fix before claiming mutation coverage |
| R9 apply overwrite window | regression v1.1 claim | blocks U4 apply unless app-stopped or re-stat |
| R10 upload named-key exposure | pre-existing | no |
| OSS shared mode, file-commit leak | pre-existing, excluded | no (MinIO lab) |

## Verified clean
- Hard facts:
  - FileSourceLocal "";
  - s3Base.Copy has no bucket ensure, and Put ensures after `resolve`;
  - dataset folders are empty-location knowledgebase rows;
  - Document before File on every writer;
  - autoModelTime returns milliseconds.
- U1 predicate reach: getAllInnermostFileIDs expands folders, and non-folder writers write "" or knowledgebase.
- Resolver: knowledgebase Files read (doc.kb_id, doc.location) (document_crud.go:43-54). So `adopted` and `adopted-differs` need no reparse, while `colliding` and `copied` do, as designed.
- U2: dataset delete still hard-deletes by mapped id with no remaining-mapping check (crud.go:604-610), so the predicate is placed correctly.

## Tests touched
None (read-only design review; no tests or mutations run).

## Verdict
SHIP WITH FIXES.
- U0, US, U1, U2, U3: implementable now. Fix the R1 wording and the R8 pins (P14, P17, P23, P24).
- U4: fix R2, R3, R4 and R9 before apply. R5 and R6 are optional. These are local changes to the state table, not a redesign.
- U5: fix R7.

Codex's verdict was REWORK. I differ because its only High item that blocks U1 (Codex A) needs multi-host clock skew, which the lab and prod are assumed not to have (unverified; binding on the upstream PR); the U4 items are fixable inside U4.
