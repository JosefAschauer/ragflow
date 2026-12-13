## Impact checked

- **`NewConsumer`** — CodeGraph callers with the limit widened to 100, followed by a repository-wide literal and helper search. The census misses two test files: `rc644_qdrant_integration_test.go` and `rc649_retraction_test.go`.
- **`processBatch`** — CodeGraph impact and source inspection. The affected tests include the RC-653 status cases, the RC-649 exit and delete-fence cases, and the RC-672 replacement cases.
- **`documentWikiPageReader`** — CodeGraph implementations and method search found `engineReader`, `fenceReader`, `rc672WikiPageReader`, `rc672Reader`, and `rc710Reader`; the enumeration includes all five.
- **`wikiContributionStore`** — CodeGraph implementations and method search found `engineWikiContributionStore`, `memoryWikiContributionStore`, `unconfiguredWikiContributionStore`, and `recordingStore`; the enumeration includes all four.

### Findings

**UNIT: NewConsumer census**  
**VERDICT: Medium — VERIFIED omission; test outcomes INFERRED.**  
**REASON:** The claimed complete census omits both the RC-644 integration consumer helper and the RC-649 R6 unit consumer. The former constructs a consumer without `WithStorage`, using `fakeReader` and a memory store, and drives delete and disable batches; the latter also has no database and drives a delete batch. These fixtures appear unaffected by D1, D2, and fold #5, but they must be accounted for under the requested census.  
**EVIDENCE:** [enumeration, lines 17–23](/home/jo/rf/ragflow_go/docs/develop/audits/rc649_acceptance_20261212/rc710_churn_enumeration.md:17), [RC-644 helper](/home/jo/rf/ragflow_go-rc710/internal/ingestion/knowledge_compile/rc644_qdrant_integration_test.go:115), [RC-644 batches](/home/jo/rf/ragflow_go-rc710/internal/ingestion/knowledge_compile/rc644_qdrant_integration_test.go:202), [RC-649 R6](/home/jo/rf/ragflow_go-rc710/internal/ingestion/knowledge_compile/rc649_retraction_test.go:20).  
**SCOPE:** Census completeness; integration and unit tiers.

**UNIT: D1 query constraint**  
**VERDICT: High — VERIFIED contradiction; resulting test failure INFERRED.**  
**REASON:** The enumeration says a batch whose winners are all `doc_deleted` or `doc_disabled` by event issues no query. With a database, `doc_disabled` is a status event and must still be read: an enabled current row makes that winner merge. Implementing the stated constraint literally would break the existing disabled-winner status tests. The no-query constraint is valid for a delete-only batch, including `newExitHarness`; it should not exclude disabled winners.  
**EVIDENCE:** [enumeration, lines 47–49](/home/jo/rf/ragflow_go/docs/develop/audits/rc649_acceptance_20261212/rc710_churn_enumeration.md:47), [status-event predicate](/home/jo/rf/ragflow_go-rc710/internal/ingestion/knowledge_compile/consumer.go:681), [status read](/home/jo/rf/ragflow_go-rc710/internal/ingestion/knowledge_compile/consumer.go:797), [disabled winner with enabled row](/home/jo/rf/ragflow_go-rc710/internal/ingestion/knowledge_compile/rc653_u5_test.go:173).  
**SCOPE:** Implementation brief and unit tests; the binding design’s E1 correctly says *neither status nor completion winners*.

**UNIT: B4/B5 replacement coverage**  
**VERDICT: Medium — VERIFIED fixture limitation; coverage change INFERRED.**  
**REASON:** The prediction that B4/B5 stay green is plausible, but it does not establish that they continue to guard preservation through the new forced-key path. Their reader returns neither the live document page nor the already-seeded merged page. Under fold #5, scoped cleanup therefore sees an affected key but no existing page ID to delete; the real seeded page can remain untouched even if the corresponding production path would delete it when its merged-page snapshot is visible. The enumeration explains why the tests stay green but does not identify this loss of representative coverage. Its integration verification list also omits B4/B5 despite saying to run them.  
**EVIDENCE:** [enumeration, lines 94–101](/home/jo/rf/ragflow_go/docs/develop/audits/rc649_acceptance_20261212/rc710_churn_enumeration.md:94), [empty reader snapshots](/home/jo/rf/ragflow_go-rc710/internal/ingestion/knowledge_compile/rc672_u4b_qdrant_integration_test.go:25), [B4/B5 fixtures and assertions](/home/jo/rf/ragflow_go-rc710/internal/ingestion/knowledge_compile/rc672_u4b_qdrant_integration_test.go:272), [scoped cleanup](/home/jo/rf/ragflow_go-rc710/internal/ingestion/knowledge_compile/consumer.go:1599), [verification list](/home/jo/rf/ragflow_go/docs/develop/audits/rc649_acceptance_20261212/rc710_churn_enumeration.md:120).  
**SCOPE:** Integration-test fidelity and verification plan; this is not a prediction that B4/B5 fail.

The F1c analysis correctly identifies the changed exercise: its second completion is inferred to drop before the prior empty-product-load path, while the test’s end-state assertions remain. The enumeration records that loss explicitly. The delete-only `newExitHarness` constraint is also supported by its migrated tables and published events. I found no additional exact slug-filter or contribution-read call assertion beyond the listed slug-filter reversal; `recordingStore` records writes, not reads.

No tests were run, as instructed. All predicted behavior after the proposed changes is inferred from source. No files were modified.

REQUEST CHANGES