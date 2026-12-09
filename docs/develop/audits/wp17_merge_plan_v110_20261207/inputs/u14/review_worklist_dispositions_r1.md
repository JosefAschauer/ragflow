# U14 worklist, sol r1 dispositions (2026-12-09, lead)

**Review:** `../../review_u14worklist_sol_r1.md`.
- **Verdict:** REVISE. 4 Medium and 10 Low findings, no Critical or High. All of them are fixed by worklist edits; none needs a new code unit.
- **Lead checks at the code:** W1 (`cmd/ragflow_server.go:544-546` is the `if`, return and close brace) and C1 (`72032afa8:general.go:259-261`, the join under `!customDelimiter`). The other findings are accepted on the review's evidence; the U14-D editor confirms each cite at the code anyway.
- **Binding:** these dispositions overrule `worklist_u14.md` wherever the two differ.

| F | Disposition |
|---|---|
| W1 | **Accepted.** Drop the (d) cite change from item 15. `:544-546` is exact, and status rows 4 and 5 are checked. |
| C1/W2 | **Accepted.** RC-614 gets the reach paragraph (register): the separator is pre-existing, and upstream's `df95cdb6b` changed the reach in the merge. The L96 line in U14-D says the same. Still C, still no fix unit: the move is upstream's own change, and it reaches upstream-profile PDFs only. |
| C2 | **Accepted.** U14-D's L29 items cover D8's second exception, "A1's `GetSession` narrowing" (PLAN.md:74). The editor reads it at the code and writes or checks its L29 line. |
| W6 | **Accepted.** U14-D writes every verifier "not checked" item named in W6 into L108's U14 record, as UNVERIFIED with its reason. The nine new engine-delete sinks (`knowledge_compile/writer.go:1150,1967,1979,2006`, `task/knowledge_compiler_wiring.go:635`, `task/pipeline_executor.go:967`) are SUSPECTED. **Owner: U14-V**, which runs a read-only check of them against L23/L24's engine-delete rule before U13a. If one is a gap, it gets a register entry and its class decides any gate. |
| W3 | **Accepted.** The "merge-introduced gap" line becomes "pre-existing, reach changed by upstream". The U13/U13a dependency on U14-B is dropped. |
| W4 | **Accepted.** Row 51 (the runtime proof of the merged Save path) is a named item of U13's DONE. U13 records the result in L108's seam paragraph. |
| W5/W9 | **Accepted.** Row 74 is closed (the layer-7 SUT-DEFECT list is empty, `inputs/u3/u3_end_plan.md:60,142`). Rows 9 and 59 are closed (PLAN.md:342-345 already carries them). Item 16 is dropped. |
| C3/W10 | **Accepted.** Row 35's live stale text is L30 `:2289` ("only `autoMigrateRuntimeModels`", now a test-only helper, `internal/dao/database_test.go:684`). It is added to U14-D. The L18 names are already gone. |
| W11 | **Accepted.** L60's two shorthand paths join item 17. |
| W12/C4 | **Accepted.** L23 already follows the code, so the PLAN §8 F1 wording is fixed in U14-R. The nil-engine sentence states both branches: a nil engine skips the qdrant memory refusal and the per-dataset drops (`user_delete.go:214`, `:233`), and `guardForkDocuments` refuses a nil engine when fork targets exist (`:651-652`). |
| C5 | **Accepted.** RC-129 is one of the seven U6 rows (PLAN.md:369), not part of the :466-468 RC-68 read. |
| W7/W13 | **Accepted.** The L108 R09 sentence moves to U14-D. U14-C stays `*.go` comment-only and is proven mechanically. U14-D depends on U14-T and U14-C. |
| W8 | **Accepted.** Drop `environments.go:372-403` from U14-C. The `ingestor_config.go:230-231` and `:263-264` cites stay. |
| C6/W14 | **Accepted.** U14-C rewrites only the remove comment (`chunk.go:2709-2710`). U14-D drops `:2605-2606` from R09: the store comment is true, since append and replace both lock `bucket/chunkID`. Row 64 (`DeleteTx`) also names its CE caller, `admin/service.go:328`, which passes `dao.DB`. |

**Round 2:** not requested. The edits are mechanical and named one by one above. The U14-D diff gets its own sol pass.

**Amendment 2026-12-09 (U14-C), reversing W8:** W8's premise was a path error.
- W8 grepped `internal/server/config/environments.go`. The removed-flag clauses are in
  `internal/common/environments.go:372,377,382,403`.
- U14-C changed those clauses together with `ingestor_config.go`. Details are in `report_comments.md`.
- The U14-D sol brief also covers the U14-C commits (`b69712df5`, `3bc93af1a`), because they go beyond the edits
  named above.
