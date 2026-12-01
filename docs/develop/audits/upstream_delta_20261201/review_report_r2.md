# Review r2 of REPORT.md (upstream delta 2026-12-01)

Reviewer: codex gpt-6.2-sol (profile: default; binary 0.172.0, exit 0, read-only, tree untouched), merged with main-agent verification. Raw Codex output: codex_r2.out (this dir).
Scope: REPORT.md at 099d9c9bf (evidence files unchanged vs. the brief); lab baseline 2ce26aad7; upstream f4ffbe063.

## F1 Recommendation: the proposed cut point excludes 8 of the 18 "replaces" commits
UNIT: REPORT.md Outcome "Lead recommendation" + "Meaning"
VERDICT: OVERSTATED (missing caveat) — report error
REASON: The report argues "merge before P-DEPLOY/P-RFCHAT/P-XLANG/P-PARSERS so the 18 rewrites are not redone", then proposes a cut point "not past about 2026-11-24". Eight of the 18 are dated after 2026-11-24, so a cut-point merge leaves them (all of theme 2, parts of 3-5) as post-merge debt anyway.
EVIDENCE: `git log -1 --date=short` on the 18: f4d99ab4f, deb00e3c6, a4b05638c, b305b6561, 50c63934d (11-26), bd1ea9daf, 0976cf30e (11-27), 753c8f94e (12-01). Only 10 are <= 11-24.
SCOPE: REPORT.md recommendation paragraph: state which themes a <=11-24 cut absorbs (1, 3 partly [8e3e549a3, ef2e601d7], 4 partly [5e69d088d, 530fbd88c], 5 partly [efa2e4c31, 3d9a070f8, 64bc9f3f4], 6) and which remain (theme 2 entirely; f4d99ab4f, a4b05638c, deb00e3c6, 50c63934d), so the operator choice is priced correctly.

## F2 Theme 5: efa2e4c31 + 3d9a070f8 do not "make metadata replace-on-save"
UNIT: REPORT.md theme 5 (and out_U5_INGEST_1.jsonl rows 42, 48)
VERDICT: WRONG (attribution) — report error; does not change a verdict
REASON: Upstream mergeDocMetadata was already "fresh values replace stored keys" at v1.0.0; the lab diverged from that before this delta. efa2e4c31 adds managedKeys (re-parse deletes stale extractor-owned keys) — a real new conflict with the lab's stored-wins union. 3d9a070f8 is the manual edit path (BatchUpdateDocumentMetadatas failure count, patchDocumentMetadata delete only when `after` empty, list valueType wraps a scalar, handler passes match/valueType); it does not touch ingestion merge semantics.
EVIDENCE: `git show v1.0.0:internal/ingestion/service/doc_state.go` lines 79-91 ("replaces stored keys with the freshly aggregated values"); `git show efa2e4c31 -- internal/ingestion/service/doc_state.go` (managedKeys); `git show 3d9a070f8 -- internal/service/document/document_metadata.go` (hunks at 683, 796-852, 1147).
SCOPE: theme 5 wording; whether 3d9a070f8 stays "yes" is judgement (it touches lab Gate A document_metadata.go), P-RFCHAT stays WAIT/ADOPT either way (13 other yes rows).

## F3 merge.py docstring states a cross-unit "worst wins" rule the code does not implement; P-SYNC ABSORB depends on it
UNIT: DESIGN.md:88 + merge.py:14 vs merge.py:73-88; REPORT.md P-SYNC verdict
VERDICT: WRONG (design/code mismatch) — report error. DESIGN.md:88 (the reviewed r1 application) says "The worst value wins when one sha appears in several units"; merge.py does not implement it. Read sha-level (the natural reading), P-SYNC flips; read package-level, the sentence is redundant with any-yes. Either way the report must say which rule produced the table.
REASON: Docstring: "Conflicting values for one sha across units: the worst wins". Code scores each (unit, sha) row on its own. Under the documented rule P-SYNC would flip to WAIT/ADOPT: its rows 92e93c40d (U2 no; U1/U4 yes) and a4b05638c (U2 no; U5 yes) would inherit "yes".
EVIDENCE: merge.py lines 14, 65-88; out_U2_SYNC_1.jsonl a4b05638c/92e93c40d "no"; verdicts.md P-DEPLOY yes U4_DEPLOY:92e93c40d, P-RFCHAT yes U5_INGEST:a4b05638c.
SCOPE: delete or implement the docstring line, and say in REPORT.md that verdicts are per-unit. On substance the per-unit reading is the right one for P-SYNC (92e93c40d's syncer hunk is a comment-adjacent 4-line conflict; a4b05638c's sync_document.go hunk is a call-site arg), but see F4.

## F4 P-SYNC ABSORB caveat: sync writes go through code that a4b05638c rewrites
UNIT: REPORT.md "Meaning" ("Only P-SYNC can be built ... without the next merge undoing part of it") and P-SYNC section
VERDICT: OVERSTATED (caveat missing) — report error
REASON: Synced documents land in the file manager via lab addFileFromKB (document_upload.go:336-337, RC-325 LockParentFolder), which a4b05638c rewrites (ownerUserID, newAFileFromKB owner matching; U5 row "yes"). ABSORB is safe only while P-SYNC work stays inside the P-SYNC read set (sync_task DAO/CompleteSyncTask for RC-68, syncer/, sync_document.go) and does not change addFileFromKB/file ownership. The 5d008556d row also describes a semantic effect (lab code reading Connector.Config gets ciphertext unless it decrypts) but is labelled textual, so P-SYNC's "semantic 0" understates merge cost (verdict unaffected: semantic does not drive the rule).
EVIDENCE: out_U2_SYNC_1.jsonl:5 (a4b05638c) and :29 (5d008556d effect text); out_U5_INGEST row a4b05638c "yes"; internal/service/document/document_upload.go:336-337; `git diff HEAD origin/main -- internal/dao/sync_task.go` empty (RC-68 claim holds).
SCOPE: one caveat sentence in P-SYNC; optionally relabel 5d008556d U2 row semantic. CodeGraph: `codegraph callers addFileFromKB` -> DocumentService::addFileFromKB (document_upload.go:328) called by insertSyncDocument (sync_document.go:170) and the update path (:456).

## F5 Theme 1 lists commits outside the 18 and a non-existent mode
UNIT: REPORT.md theme 1
VERDICT: WRONG (minor) — report error
REASON: (a) 687a9dc87 and 2c15dfcda are "no" rows (merged.tsv), yet presented under "the 18 replaces commits". (b) `--deepdoc` is not a mode flag on origin/main (modes: admin, api, ingestor, syncer, chatter, migrate; deepdoc is `--deepdoc-device`). (c) The mode flags are not from 92e93c40d: at 92e93c40d the community binary had no mode flags (all services in one process, migrate+superuser automatic); 687a9dc87 re-exposed single modes; origin/main moved to kingpin (a1f71b8fd/441796362 chain). The standalone-migrates behaviour is already in 92e93c40d (help text "Database migration and superuser initialization run automatically"), not first in 687a9dc87.
EVIDENCE: `git show origin/main:cmd/ragflow_server.go` :78 modes list, :71 deepdoc-device; `git show 92e93c40d:cmd/ragflow_server.go` :56-70, :124-140; `git show 687a9dc87 -- cmd/ragflow_server.go` (+modes, InitDB standalone||migrate pre-existing on the - side).
SCOPE: theme 1 wording; mark 687a9dc87/2c15dfcda as context, not members of the 18.

## F6 "deletes ... tables" is wrong for 8e3e549a3 and 753c8f94e
UNIT: REPORT.md themes 2 and 3
VERDICT: WRONG (minor) — report error
REASON: Both commits drop the models from community AutoMigrate (753c8f94e moves them to fileCommitDataModelsEE()); neither drops a table. 8e3e549a3 adds TestAutoMigrateLeavesEnterpriseEvaluationHistoryUntouched to prove existing tables are kept. Lab evaluation use also spans user_delete.go:870-1011, not 870-994.
EVIDENCE: `git show 8e3e549a3 -- internal/dao/database.go internal/dao/database_test.go`; `git show 753c8f94e -- internal/dao/database.go`; `grep -n Evaluation internal/admin/user_delete.go` (870-1011).
SCOPE: wording; the build-break conclusion stands (entity types are deleted).

## F7 Model-type: "data migration" overstated; Decision divergence predates the delta
UNIT: REPORT.md theme 6; lead_overrides.jsonl 5e5589ddb
VERDICT: OVERSTATED — report error (low)
REASON: Upstream Decision=1<<7 already at v1.0.0; the lab moved Decision to 1<<9 before this delta. The only new collision is Scoring=1<<8 vs lab VisionRerank=1<<8. The lab can allocate Scoring to a free bit (1<<10) with no stored-data change (lab is a fresh deployment, no prod data migration). A data migration is needed only if the lab adopts upstream numbering. Override cites "types.go:28" for VisionRetrieval; it is :45-46 (28 is the type decl).
EVIDENCE: `git show v1.0.0:internal/entity/types.go` (Decision 1<<7); internal/entity/types.go:45-56; `git show 5e5589ddb -- internal/entity/types.go`.
SCOPE: theme 6 wording ("bit allocation; a data migration only if numbering is unified"). Note: upstream also hard-codes decision=128/scoring=256 in origin/main internal/dao/model_migration.go:66-67 (code, resolved at merge, not stored data).

## F8 Unit-tier guard line citations
UNIT: REPORT.md "Unit tier would fail after the merge"
VERDICT: WRONG (minor citations) — report error; conclusion holds
REASON: TestNoInlineVectorColumnVocabulary matches `Sprintf("q_%d_vec"` and `"q_"+...+"_vec"`. chunkstore.go:144 and :174 are Errorf format strings (not matched); the lab-only Qdrant hits are chunkstore.go:159, chunkstore_search.go:110, :621, docengine.go:559.
EVIDENCE: `git show origin/main:internal/common/vector_column_vocabulary_test.go` :44-45; grep over lab internal/engine/qdrant.
SCOPE: citation list.

## F9 (Codex, verified) P-SYNC: 8d301ed26 / c451c648a delete shipped connectors; under BRIEF.md:43 these rows are "yes"
UNIT: out_U2_SYNC_1.jsonl rows 8d301ed26 and c451c648a; REPORT.md P-SYNC ABSORB
VERDICT: WRONG (row label; flips a package verdict) — report error. Severity High.
REASON: BRIEF.md:43 defines yes as upstream "implements, rewrites, deletes or moves-to-ee a capability the lab implemented or relies on". 8d301ed26 moves the DingTalk AI Table Go connector to an ee stub; the prod fork ships that connector (/home/jo/rf/ragflow_p1/common/data_source/dingtalk_ai_table_connector.py, vendored in vision_sidecar/vendor/common/data_source/) and the lab registers it (internal/syncer/connector/builtin.go:53). Full fork parity means the lab relies on it. c451c648a deletes feishu_wiki (lab builtin.go:31, Go-only upstream feature; "all upstream Go features" scope); its row's "lab only mentions feishu_wiki in vendored-python audit JSON" is false (lab Go files feishu_wiki.go, feishu_wiki_test.go, builtin.go).
EVIDENCE: `git show 8d301ed26 --stat`; `git grep -l dingtalk_ai_table HEAD`; BRIEF.md:43-45.
SCOPE: lead override U2_SYNC:8d301ed26 (at least) -> yes, rerun merge.py; P-SYNC becomes WAIT/ADOPT by rule. Substance: work scoped to RC-68 (dao/sync_task.go, identical on both trees) is still safe to start now; the merge must keep the fork-parity connector as lab code. The report should say exactly that instead of "Only P-SYNC can be built ... now".

## F10 (Codex, verified) "None reaches the fork path" is overstated
UNIT: REPORT.md P-SYNC section, last sentence
VERDICT: OVERSTATED — report error. Severity Medium.
REASON: forkrun/admit.go:23-27 refuses a fork-profile re-parse in the syncer; it does not stop sync writes. insertSyncDocument publishes (InsertDocument, location, addFileFromKB, metadata) before StartParseDocuments and commits directly when AutoParse is off (sync_document.go:160-190). The upstream hunks (4572889e8 versioning hook, a4b05638c owner arg, 5ee1ed2eb preview cleanup, 8d301ed26 rename re-align) all sit on that write path and run for fork-profile datasets too.
EVIDENCE: internal/service/document/sync_document.go:156-190; internal/ingestion/forkrun/admit.go:23-27.
SCOPE: reword to "none changes the fork parse path; the sync write path they touch also serves fork-profile datasets".

## F11 (Codex, verified) deb00e3c6: the lab does NOT already defer external cleanup
UNIT: REPORT.md theme 3
VERDICT: WRONG — report error. Severity Medium.
REASON: Lab deleteUserData runs data.deleteExternalData (chunks/objects) before the row transaction and only drops dataset stores / releases file objects after it; deb00e3c6 moves external cleanup after commit. Opposite ordering of the main external delete, so "as the lab already does in its own form" is wrong; the merge must choose one ordering (it changes what is retryable after a failure). Same shape for f4d99ab4f: lab drops vision before the tx (crud.go:602) and wipes the visual graph after (crud.go:740), upstream defers all external cleanup.
EVIDENCE: internal/admin/user_delete.go:149-170; internal/service/dataset/crud.go:542-547, 602, 650, 740-743; `git show deb00e3c6`, `git show f4d99ab4f -- internal/service/dataset/crud.go`.
SCOPE: theme 3 and theme 5 wording; merge-time ordering decision.

## F12 (Codex, verified) Theme 2 "The merge must remove the lab's file-commit work" contradicts fork parity
UNIT: REPORT.md theme 2, last sentence
VERDICT: OVERSTATED — report error. Severity Medium-High (it steers the operator decision).
REASON: File commits are a prod fork feature (/home/jo/rf/ragflow_p1/api/db/services/file_commit_service.py; vendored in vision_sidecar manifest). 753c8f94e moves community registration to fileCommitDataModelsEE() and deletes the community code; that forces a conflict, not removal. Lab rules ("never retire a working prod feature", full fork parity) point to keeping it as lab code; removal needs an explicit operator decision. RC-157/RC-199 "D candidates" are conditional on that decision.
EVIDENCE: `git show 753c8f94e -- internal/dao/database.go`; ragflow_p1 file_commit_service.py; vision_sidecar/manifest.json:922,1362.
SCOPE: theme 2 and the RC-157/RC-199 D-candidate wording.

## F13 (Codex, verified/suspected) Shared-schema list needs edition qualifiers and the sidecar connector reader
UNIT: REPORT.md "Shared schema with the sidecar"
VERDICT: OVERSTATED — report error. Severity Low-Medium.
REASON: 4572889e8's version tables/column are EE-only in the community build (origin/main internal/dao/stub.go datasetVersion*/chunkVersion* return nil; requireDatasetVersionColumnEE no-op; datasetversion/stub.go no-ops). 5d008556d encrypts connector.config credentials; the sidecar's vendored Peewee Connector model has `config` (vendor/api/db/db_models.py:1729-1735) and vendored services select it, contrary to the U2 row's "sidecar does not read the connector table". Whether a deployed sidecar mode reads it is SUSPECTED, not verified.
EVIDENCE: `git show origin/main:internal/dao/stub.go` ~44-62; vision_sidecar/vendor/api/db/db_models.py:1729.
SCOPE: wording; merge-time check of sidecar connector reads.

## F14 (Codex, partly verified) "lab startup never migrates" needs the topology qualifier
UNIT: REPORT.md theme 1
VERDICT: OVERSTATED (minor) — report error. Severity Low.
REASON: True for the lab deployment (docker/compose.go-app.yml runs `--api`/`--ingestor`/`--admin` directly), but the repository's docker/entrypoint.sh:158-162 runs `--migrate` before any Go mode when the Go backend is enabled.
EVIDENCE: docker/compose.go-app.yml:68,125,153; docker/entrypoint.sh:158-162.
SCOPE: wording.

## Verified clean (load-bearing claims that hold)
- 106 conflicting files; web 19, service/document 12, service/file 7 (merge_tree_conflicts.txt, first line is the tree OID).
- 555 non-merge commits v1.0.0..origin/main.
- 18 distinct "yes" shas = union of verdicts.md yes lists.
- 17 lab non-merge commits on internal/*file_commit* since v1.0.0; sidecar FileCommit at vendor/api/db/db_models.py:1391.
- f4d99ab4f: deleteDataset split into DeleteDatasetTx + CleanupDatasetExternal; lab crud.go:523 deleteDataset with dropUpstreamStoreAfterDelete:758, wipeVisualGraphAfterDelete:773.
- 5d234f50b: api_key widened to varchar(4096) (also drops idx_api_key_provider_id); sidecar vendor/api/db/db_models.py:1886 CharField(max_length=512); lab entity size:512.
- RC-325: origin/main addFileFromKB has no transaction and no LockParentFolder (git grep empty on origin/main); lab document_upload.go:336-337.
- RC-68: internal/dao/sync_task.go identical on HEAD and origin/main.
- 64bc9f3f4 vs forksettings/parser_config.go:69 html4excel; chat_fork.go:387,392 refusals; forkrun admit.go:23-27 syncer refusal; chunkstore_search.go:115-116 min_score ignored.

## Codex findings not adopted / adjusted
- Codex rated a4b05638c (U2 row "no") as a verdict-flipping WRONG. Under the implemented per-unit rule the U2 hunk is a call-site argument; the ownership rewrite is in document_upload.go (U5, outside the P-SYNC read set). Kept as caveat F4 plus the rule question F3; not counted as a separate flip (F9 flips P-SYNC anyway).
- Codex's "a ~11-24 cut excludes a4b05638c, f4d99ab4f, 753c8f94e" is subsumed in F1 (8 of 18 excluded). Ancestry check against 8c6803467 (last first-parent commit <= 2026-11-24): `git merge-base --is-ancestor` gives the same 10 in / 8 out as the author dates.

## Verdict: REVISE (last round; fixes are bounded text edits plus one lead override and a merge.py rerun, no re-exploration)

Required changes, all report errors:
1. F9 (+F3): add lead override U2_SYNC:8d301ed26 -> yes (and decide c451c648a); state the cross-unit rule actually used; P-SYNC becomes WAIT/ADOPT by rule. Rewrite "Meaning"/recommendation: RC-68-scoped sync work (dao/sync_task.go, identical on both trees) can start now; the merge must keep the DingTalk AI Table connector and the RC-325 guard.
2. F1: say which of the 18 a <=2026-11-24 cut absorbs (by ancestry) and that the rest (theme 2 entirely; f4d99ab4f, a4b05638c, deb00e3c6, 50c63934d at least) stays post-merge debt either way.
3. F12: theme 2 "must remove" -> "must decide; fork parity says keep as lab code".
4. F11, F2, F10: correct theme 3 (deb00e3c6 ordering), theme 5 (efa2e4c31 managed keys; 3d9a070f8 manual edit path; f4d99ab4f ordering), P-SYNC fork-path sentence.
5. Minor wording/citations: F5, F6, F7, F8, F13, F14.

Remaining risk after these changes:
- Explorer rows were spot-checked, not re-read: other "no" rows may carry the same "deletes a shipped capability" miss as F9 (P-DEPLOY/P-RFCHAT verdicts are already WAIT/ADOPT, so only P-SYNC is verdict-sensitive). Report-method gap, not a regression.
- No merged tree was built; semantic conflicts beyond the cited rows surface at merge time (merge-time matter, already caveated).
- Sidecar reads of connector.config after 5d008556d encryption: SUSPECTED, merge-time check.
- Cut analysis: ancestry confirmed for one candidate cut (last first-parent commit of origin/main committed <= 2026-11-24, 8c6803467): 10 of 18 are ancestors, the same 8 are excluded. A different cut commit must be re-checked.

Residual classification: F1-F14 are all report errors (wording, labels, or rule application). The underlying conflicts themselves (bit allocation, user/dataset delete ordering, file-commit keep-vs-drop, RC-325 guard, connector keep, inline q_%d_vec) are pre-existing divergence to be handled at merge time; none is a regression introduced by the report.

Impact checked: CodeGraph CLI (initialized) — `codegraph callers addFileFromKB` (DocumentService:328 <- insertSyncDocument sync_document.go:170, update path :456; FileDAO:612 <- InitDatasetDocs), `codegraph callers deleteDataset` (<- DeleteDatasets + tests); Codex additionally traced LockParentFolder (8 callers), mergeDocMetadata (<- docStateUpdater.apply), ModelType constants (bitmask methods), EvaluationDataset (<- deleteDatabaseRows in the user-delete tx). Upstream side via `git show`/`git grep origin/main` (not indexed). Literal sweeps (q_%d_vec, Evaluation, connector names) by grep.
