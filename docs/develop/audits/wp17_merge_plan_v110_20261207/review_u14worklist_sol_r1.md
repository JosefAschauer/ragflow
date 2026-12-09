# Review: U14 worklist (sol r1)

Scope: `inputs/u14/worklist_u14.md` against `sweep_u14.md` (rows 1-78), `status_u14.md`, `verify_{a,b,c,d}_*.md`;
code and rebase doc at wp17 `b3435a7e5` (BASE `72032afa8`). Narrow question: dropped or mis-assigned items, and
false claims of fact. Reviewer: codex gpt-6.2-sol (profile: default; Codex 0.175.0, read-only, EXIT 0; verdict REVISE), plus in-model
checks of the same scope. Every Codex finding below was re-checked at the cited file:line.

## Findings (in-model, verified at the code)

W1 | UNIT U14-D item 15 (and status row 4/5) | VERDICT FALSE CITE | The worklist tells the editor to change L108 (d) to
`cmd/ragflow_server.go:543-544`. At b3435a7e5 the `if serverType == common.ServerTypeStandalone && forkmode.Enabled()`
is :544, `return errors.New(...)` :545, `}` :546, so the current `:544-546` (doc :5024 and L18 :1052) is exact;
verify_d (L108 "(d): cmd/ragflow_server.go:544-546") and verify_a (L18 ":544-546") agree. The edit would make a correct
cite stale. EVIDENCE `grep -n "ServerTypeStandalone && forkmode.Enabled" cmd/ragflow_server.go` -> 544; `sed -n 544,547p`.
SCOPE drop the cite change from item 15; record rows 4/5 as checked (no edit). Severity Medium (doc). VERIFIED.

W2 | UNIT U14-B / RC-614 | VERDICT CLAIM INCOMPLETE ("pre-existing") | The separator is byte-equivalent (BASE
`pdfContinuationSeparator` general_pdf_continuation.go:123-130 == tip `pageContinuationSeparator`
page_continuations.go:155-163, same no-space rune set) and df95cdb6b is not in BASE, so the divergence from invariant
297 is pre-existing. But the reach is not: at BASE the join ran only in `GeneralChunker` flushBody under
`if !customDelimiter` (72032afa8 general.go:259-261); at the tip it runs unconditionally in
`Parser.assembleDocument` (pdf/parser.go:635), i.e. on every DeepDOC PDF parse in the upstream pipeline (callers
`component/pdf_parser_model.go:157`, `pdf_vision_dispatch.go:3463`, `parser_type.go:151` -> `pdf_parser_common.go:508`),
whatever the chunk method or delimiter. The predicate is near-identical, not identical (BASE `removeTag`,
`PreserveOrder`; tip `TableItem`/`Image`). Fork-profile PDFs still run the sidecar, so "upstream-profile only" and
class C hold. SCOPE RC-614 Reach line and the U14-B row: "pre-existing separator; reach widened by df95cdb6b from the
general chunker without custom delimiter to every DeepDOC PDF". No fix unit needed. Severity Low. VERIFIED.

W3 | UNIT worklist :19-21, U14-R | VERDICT STALE AFTER CORRECTION | Scope still says "One merge-introduced gap: L96
(U14-B below)", and U14-R still writes "U13/U13a dependency on U14-B", while the U14-B row and Order 2 say
pre-existing, no fix unit, no gate. An executor of U14-R would add a dependency on a unit that does no work.
SCOPE drop the U13/U13a-on-U14-B dependency (or make it "on the U14-D L96 line"); fix :21. Severity Low. VERIFIED.

W4 | UNIT U13 (owner list :36-40) | VERDICT DROPPED | Sweep row 51 (runtime proof of the merged Save path,
`fileCommitSvc.RecordPageEdit`, a U13 post-deploy item whose result U14 records; L108 :5046-5047) is in no unit and
not in the "U13's DONE" list; the PLAN U13 row (PLAN.md:342) does not name it either. SCOPE add it to the U13 DONE
list. Severity Low. VERIFIED.

W5 | UNIT U14-R | VERDICT DROPPED (closed, not recorded) | Sweep row 74 (layer 7 SUT-DEFECT list -> register) is not
in the worklist. It is resolved: empty (`inputs/u3/u3_end_plan.md:60`, `:142`; `report_layer7_r1.md:109`). SCOPE one
line in U14-R: "row 74: empty, nothing to register". Severity Low. VERIFIED.

W6 | UNIT U14-D items 9-16 / L108 record :41-44 | VERDICT DROPPED (verifier not-checked items) | The "Not run" and
"recorded UNVERIFIED" lists omit: verify_a L1 `vendor_tool.py verify`, L9 manual entrypoint pin, L10 weight hashes,
L14 runtime probes, the L18/L38 `deleteDatabaseRows` row order read from comments only (verify_a :264-265); verify_a's
nine new engine-delete sinks (knowledge_compile/writer.go:1150,1967,1979,2006; task/knowledge_compiler_wiring.go:635;
task/pipeline_executor.go:967) "owned by later sections, not judged here" which no other range judged (grep of all
four reports: only verify_a mentions them); verify_b L30 "channel apology reply" clause; verify_d `b5.log` claim.
SCOPE add to the L108 U14 verifier record as UNVERIFIED (or name an owner for the sinks). Severity Low (sinks:
SUSPECTED gap, the classification is unrun). VERIFIED that they are absent from the worklist.

W7 | UNIT U14-C / Order :110-113 | VERDICT INTERNAL CONTRADICTION | Order says the L108 R09 sentence (a markdown
line) changes in U14-C's commit, and U14-C is "proven comment-only mechanically: every changed line of its diff is a
comment line". A rebase-doc line is not a Go comment line; the proof fails or must exclude the doc. SCOPE either move
the R09 sentence to U14-D or scope the mechanical check to `*.go`. Severity Low. VERIFIED.

W8 | UNIT U14-C row 62 | VERDICT FALSE CITE | `environments.go:372-403` holds env reads (OpenDataLoader, PaddleOCR,
SoMark); none of R16's nine removed flags occurs anywhere in `internal/server/config/environments.go`
(grep over all nine names: no hit). status_u14 row 62 already said "not found". SCOPE drop environments.go from U14-C;
`ingestor_config.go:230-231, :263-264` is correct. Severity Low. VERIFIED.

W9 | UNIT U14-D item 16 / sweep rows 9, 59 | VERDICT MOOT | PLAN.md:342 (U13) and :343 (U13a) already read
"decision B: not U7-U9"; PLAN.md:345 already lists L34 and L58 and "L5, L13, L21, L28 (U0 'For U14')", and says U3
writes the deferred-refusal rows. SCOPE record rows 9/59 as done; no edit. Severity Low. VERIFIED.

W10 | UNIT U14-D item 11 / sweep row 35 | VERDICT VACUOUS | "Replace the stale names (row 35)": `migrateSchema`,
`withMigrateLock`, `migrateLockName` have 0 hits in the rebase doc; `autoMigrateRuntimeModels` (:2289, L30) still
exists in code. Nothing to replace in L18/L38. SCOPE drop or say "checked, none left". Severity Low. VERIFIED.

W11 | UNIT worklist :33-34 (L60) | VERDICT MIS-ROUTED | The L60 path expansions are sent to "U14-D item 17", which
lists only L17 and L19; verify_d calls L60 "Stale cites: none" (short-form names resolve). SCOPE either add L60 to
item 17 or drop the ANCHOR-STALE label. Severity Low. VERIFIED.

W12 | UNIT U14-D item 12 / status row 28 | VERDICT MIS-ASSIGNED | L23 already follows the code (status row 28 LANDED;
user_delete.go:611-613 says profiles are read through the caller's db, the purge writes through dao.DB). The stale
text is PLAN §8 F1 ("guard uses dao.DB"), which no unit fixes. SCOPE move the F1 wording fix to U14-R (PLAN edit).
Severity Low. VERIFIED.

W13 | UNIT U14-D dependency column | VERDICT INCONSISTENT | The table says U14-D depends on U14-T only; Order 1 says
U14-D runs after U14-T and U14-C (cites shift). SCOPE add U14-C to the Depends column. Severity Low. VERIFIED.

W14 | UNIT U14-C row 61 | VERDICT CITE OFF BY ONE | The `removeChunkImage` lock claim is chunk.go:2709-2710 ("It takes
the same / per-chunk lock as storeChunkImage"), not :2710-2711. Cosmetic; the editor reads the span. Severity Low.
VERIFIED.

## Checked clean (claims of fact)
- L7 split: document_metadata.go:68 and :640 both call `common.SplitCombinedMetadataValues` (VERIFIED).
- L41: `SeedSystemSettings` at database.go:827; runner.go:104-116 baseline branch; `migrateColumnWidths` migration.go:166.
- F1/F2: query_scope.go:76 `ListReadableDocumentIDs`; route.go:761 `implicitScope`, :762 readable read, :769 counts read;
  43ee1ef65 retrieval.go:183 same `ListReadableDocumentIDs` call.
- L30: chat_channel_context.go:40 `PrepareChatChannelCompletion`, guard :93.
- L60 content: lexicalSpecVersion :28, lexicalFields :43-51 == query_builder.go:79-85; ES default ^10/^5 chunkfuncs.go:73.
- L17: backends_default.go:74ff qdrant case; doc lines 336, 838, 874, 898, 975, 1098, 1860, 2031, 2036, 2216, 2270,
  3376, 4920 hold the stale text the items name.
- U14-C rows 61-64 texts present (chunk.go:2604-2606, ingestor_config.go:230-231/263-264, ingestion_service.go:721-724
  and :731-733 duplicate, user_delete.go:149-150). Row 64 is incomplete rather than false (CE caller admin/service.go:328
  passes dao.DB; an EE tx caller is still possible): its failure state covers that.
- Sweep rows 17 (L17 D6/U10 line present), 30 (L104 :20-23 agrees), 34 (RULED U3) need no U14 work.

## Cross-table (row -> unit)
1 V | 2 verifier (L42 c HOLDS, L101 d HOLDS) | 3a D1 | 3b D2 | 3c D3 | 3d D4 | 4,5 D15 (W1) | 6-8 landed, verify_d L108 |
9 D16 (W9) | 10 landed | 11 D10 | 12-16 D5-D7 | 17,18 landed | 19-22 landed | 23 D11 | 24-27 landed | 28 W12 |
29 D12 | 30-33 landed | 34 U3 | 35 D11 (W10) | 36,37 landed | 38 D10 | 39,40 landed | 41 D15 | 42 D13 | 43 landed |
44 D14 | 45,46 landed | 47 D15 | 48-50 landed | 51 DROPPED (W4) | 52,53 landed | 54 R (RC-615) | 55-57 landed |
58 dup | 59 W9 | 60 D21 + D9 | 61-64 C (W8, W14) | 65 D15 | 66,67 T | 68 landed | 69-73 R | 74 DROPPED (W5) |
75 verifier done, D15 record | 76 R | 77 D15 | 78 aggregate (not re-read; residual).
Verifier: L7 D8, L41 D9, L96 U14-B/D; ANCHOR-STALE L17/L19 D17, L18 D11, L27/L30 D18, L29 D6, L38 D10, L39/L40/L47/L57
D19, L58/L64/L71-L79 D20; not-checked items W6.

## Codex gpt-6.2-sol findings (each re-checked)

C1 = W2, raised to Medium | UNIT U14-B / RC-614 | Codex (High) adds the other half of the reach change: BASE ran the
join in the General chunker on units from any PDF backend; at the tip it sits only in DeepDOC's `assembleDocument`
(pdf_parser_common.go:495-508: tcadp/other methods return before the DeepDOC branch), so non-DeepDOC backends lost the
join while DeepDOC custom-delimiter and non-General paths gained it. Separator pre-existing; reach change is upstream's
own refactor (df95cdb6b), merge-introduced for the lab. Upstream-profile only (sidecar owns fork PDFs); the lab has no
upstream dataset, so C stays tenable, but RC-614 and the worklist must state both reach changes. Medium. VERIFIED.

C2 | UNIT U14-D (L29) / sweep row 49 | VERDICT DROPPED | PLAN.md:74 (D8) names two exceptions, M3 and "A1's
`GetSession` narrowing"; `grep -n GetSession go_lab_rebase_prompt.md` has no hit, and status row 49 left it "not read".
No worklist item adds or checks it. SCOPE add the A1 exception to the L29 edits (items 5-7). Medium. VERIFIED.

C3 = W10, upgraded | UNIT U14-D item 11 / row 35 | The live stale name is L30 :2289: "a server-mode start does not
migrate `knowledgebase` (only `autoMigrateRuntimeModels`)"; at the tip `autoMigrateRuntimeModels` is a test helper
only (internal/dao/database_test.go:684; every hit is in `_test.go`). Item 11 points at L18. SCOPE add the L30 :2289
edit. Low. VERIFIED.

C4 | UNIT U14-D item 12 / row 29 | VERDICT IMPRECISE | A nil engine skips the qdrant memory refusal and the per-dataset
drops (user_delete.go:214, :233), but `guardForkDocuments` refuses a nil engine when fork targets exist (:651-652). The
"nil-engine sentence" must state both branches. Low. VERIFIED.

C5 | UNIT U14-R | VERDICT MIS-CITED | "RC-68 and RC-129 re-triage (PLAN §8 :466-468)": :466-468 is the RC-68 connector
read; RC-129 (word-space loss against the tag's join rule) is PLAN.md:369, one of the seven U6 rows already listed.
SCOPE drop RC-129 from the re-triage clause (it is covered by the U6 list). Low. VERIFIED.

C6 (refines W14) | UNIT U14-C row 61 | The store comment (chunk.go:2604-2606, "Every mode holds the same per-chunk lock")
is true: append and replace both lock `bucket/chunkID` (:2619). Only the remove comment (:2709-2710, "the same
per-chunk lock as storeChunkImage"; remove locks `bucket/objectKey`, :2721) is false. L108 R09 (doc :4979-4980) wrongly
lists both. SCOPE U14-C rewrites only the remove comment; the R09 sentence drops `:2605-2606`. Low. VERIFIED.

Codex also confirmed W1 (cite :543-544 wrong), W4 (row 51 result owner), W5/W9 (rows 59, 74 settled), W6 (verifier
exclusions: adds L31 historical rename gap and verify_b's sidecar-beyond-bytes limit; it read b5.log and found the
help probes and the unknown-flag control), W8 (environments.go), W11 (L60 routing).

## Verdict
REVISE (no Critical/High after verification; 4 Medium: W1, C1/W2, C2, W6; the rest Low).
