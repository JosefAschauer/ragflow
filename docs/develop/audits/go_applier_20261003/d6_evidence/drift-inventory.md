# Fork drift inventory (candidates, not a verdict)

Fork head 3ce39fb67 (fix(inv-169)). Production deploy revision UNKNOWN; dates are committer dates (upstream commits carry upstream dates, merged into the fork later), not deploy times. This is an inventory of candidates only.

Counts (git log 3ce39fb67 --since=<date>, path set: naive.py, nlp/__init__.py, pdf_parser.py, docling_parser.py, task_executor_refactor/, flow/splitter/, task_service.py, *element_grouping*, *ocr_config*, *table_es_metadata*):
- since 2026-03-09 (Dividing the Sky): 252 commits (7 Mar, 10 Apr, 19 May, 30 Jun, 64 Jul, 54 Aug, 68 Sep); many are wiki/compilation/enrichment noise
- since 2026-07-31 (Conquest of Civilization): 124 commits
- Full list: all.txt in this directory (hash, date, subject)

## Most chunking-relevant (mechanism notes)
1. 9b05e5c67 2026-08-05 delimiter is chunk boundary, drop token_size atom-split: new merge_paragraphs (OVER_CAP default) used by naive_merge/_with_images; always split a section on delimiter; changes chunk boundaries/sizes directly.
2. deb3d0c20 2026-08-01 strict chunk_token_num cap on txt/PDF/email: naive_merge overshoot check moved before append, overlap re-checked, oversize atoms split (later partly reverted by #1; net window between 08-01 and 08-05).
3. d4ceeee4e 2026-08-02 collapse 6 delimiter parsers into rag/nlp/delim.py: longest-first sort, dedupe, no re.I, CRLF normalised; get_delimiters is a shim; changes how the delimiter field splits.
4. 776b9371f 2026-07-31 drop re.I from delimiter finditer (nlp): case-insensitive delimiter matching removed.
5. 4b4a6e72f 2026-08-07 unify TokenChunker merge; strip coord tags in Python JSON merge at overlap>0 (nlp/__init__).
6. 4bb522d11 2026-09-03 parser_config delimiter defaults unified on one constant (naive.py, nlp, txt_parser, chunk_service).
7. e8bb534b9 2026-06-25 naive_merge splits oversized sections and counts overlap tokens correctly (nlp, +34 lines).
8. c1820fc3f 2026-09-23 / 498fd9b7c 2026-09-22 element grouping: dataset grouping forces PDFs atomic (chunk_token_num 0); doc-type-aware clamp in naive.chunk(); only for runs with grouping on, plus chunk_builder wiring.
9. 243d215d7 2026-07-03 attach source_blocks to merged naive+PDF chunks (boundaries unchanged); 4348c38d4 2026-07-03 docling element labels / visual-block gating.
10. 50c2b0ba7 2026-07-02 page-scope docling converts (page_range threaded); c8a55ce26 2026-06-26 shift absolute page index to relative slice in crop; 5d4cb85e7 2026-06-29 page-index shift helper; e595c2b13 2026-05-30 align Docling page ranges: all affect Docling page spans on paged tasks.
Also notable: 982b9c7b2 2026-07-18 pdf_parser non-Latin word boundaries and OCR fallback skip; 292a1a856 2026-03-10 garbled PDF text falls back to OCR; 2846a9399 2026-04-27 removed hardcoded page_to=299 (inconsistent splitting full vs partial import); c446c403d 2026-04-27 chunked parse_into_bboxes for PDFs >50 pages (_to_global_boxes); eeb89d604 2026-04-25 docling native chunking endpoints and 5db1b296f 2026-06-04 fallback from empty native chunks; ff5971448 2026-06-03 force-merge short markdown headers (md only); 3a829fb6d 2026-06-26 VLM PDF only first 12 pages fix + default page range; fe46244d3/d2a18d5c4/17e3aad7a 2026-06-16..17 non-DeepDOC PDF task pagination (task_service); bfccb5177 2026-09-03 no per-page tasks for resume docs; 85a66bff5 2026-07-23 multilingual OCR + chunk_builder tweak; e778517e9 2026-08-17 table header kept with table (docling_parser, nlp); 1b2da645c 2026-06-24 dedupe markdown tables; 2a132d281 2026-08-18 parent chunk extra newline; d94396ff9 2026-09-01 consecutive images (naive.py); b36314699 2026-06-03 task executor refactor (claimed functionally equivalent); 69264b3a7 2026-04-03 pipeline refactor; 27329b40e 2026-04-10 parser structure refactor.

## Caveats
- Production revision unknown; Dividing the Sky (2026-03-09) predates everything in window A, Conquest (2026-07-31) predates 9b05e5c67/deb3d0c20/d4ceeee4e only if deployed code was older than their dates.
- Diffs skimmed only for the commits listed; the remaining 200+ are non-chunking (wiki, compilation, models, metadata, enrichment).

## Full list (since 2026-03-09)
cc916f926 2026-09-26T19:44:17Z fix(inv-164): close v0.27.2 merge review findings (gpt-6-sol + invariant verifier)
8226e37e9 2026-09-26T19:05:13Z merge: integrate upstream v0.27.2 fork-authoritatively (invariant 164)
e5cc67ce1 2026-09-26T08:26:17Z feat(inv-162a): page-bearing, order-safe PDF outline + backfill
295a82566 2026-09-25T23:03:14Z feat(retrieval): navigation pages (TOC / back-of-book index) are pointers, never evidence (inv-160)
af8c056ba 2026-09-25T09:33:46Z feat(retrieval): element groups are display + link data, never ranked (inv-157)
89dd1f2e9 2026-09-24T15:38:11Z fix(enrichment): close gpt-6-astra review findings on this session's commits (inv-156d)
51c788c8d 2026-09-24T15:06:34Z fix(ingestion): every chunk id includes where the chunk is; parent ids scoped to the document (inv-156a)
a0fd70a2d 2026-09-24T11:27:42Z fix(grouping): repeated headings keep their own chunk; a section is one group (inv-156)
e90798b50 2026-09-24T08:08:54Z feat(enrichment): group display panels show members without their parser context (inv-155)
a0009c0f5 2026-09-23T20:15:33Z fix(enrichment,executor): running enrichment honours cancel; torch probe skips pip for installed torch (inv-153f, 154)
d72a96d20 2026-09-23T19:00:43Z fix(enrichment): hosted-VLM partial failures retry narrowly, not the whole lane (inv-153e)
85ca345dc 2026-09-23T17:21:25Z fix(enrichment): dataset-authoritative grouping VLM, lock-aware queue, honest VLM lane, settle rows carry kb_id (inv-153)
c1820fc3f 2026-09-23T13:30:55Z fix(grouping): dataset Element grouping forces PDFs atomic over per-document chunk size (inv-147f)
a1ec55458 2026-09-23T12:47:51Z fix: pre-rebase cleanup — parse/pool/grouping bugs, v0.27.1 merge regressions, test-harness integrity (inv 147e, 150-152)
f3f269ccb 2026-09-23T07:56:51Z fix(docling): give picture-parented captions a flow ordinal so photo-grid docs group (inv-147d)
d549e5929 2026-09-22T16:35:06Z fix(task-executor): reap orphaned in-flight tasks so a dead worker can't deadlock reparse (inv-149)
498fd9b7c 2026-09-22T07:55:22Z fix(vision-enrichment): doc-type-aware element grouping — honor atomic 0 only where a doc will group (inv-147c)
2c9f080a1 2026-09-21T15:07:59Z feat(dataset-settings): "Element grouping" toggle — reachable fused-children/grouping mode (invariant 147)
660d805e7 2026-09-19T18:42:37Z wip(vision-enrichment): reconstruction matcher — fold terra review (2 fixes)
d6bd8739f 2026-09-19T18:35:29Z wip(vision-enrichment): reconstruction matcher — artifact-atomicity fix + 7 unit tests
dd6ae6646 2026-09-19T16:01:32Z wip(vision-enrichment): reconstruction slice-1 foundation (docling flow helper + geometry matcher)
7c3f805b2 2026-09-19T14:14:20Z fix(vision-enrichment): gate cv_claimed on a real emit; record live-run + gpt-6-astra findings
6b26e6f1c 2026-09-19T13:30:09Z feat(vision-enrichment): caption↔figure binding — caption_visual abstain candidate (RFC §3c)
900149481 2026-09-19T08:35:08Z fix(vision): upright citation crops — encoder orientation separate from crop coordinates
35cbf2993 2026-09-14T19:26:21Z fix(vision-enrichment): repo-aware review (kimi-k3) — close reparse race + MySQL re-stamp
0293c0fe0 2026-09-14T15:08:33Z fix(vision-enrichment): P3a review-fixes (kimi-k3) — heading-prefix word boundary
c681c7b86 2026-09-14T14:59:01Z fix(vision-enrichment): P2-4b review-fixes (kimi-k3) — fail-close, lane_off, zip assert
672fc08b6 2026-09-14T14:44:36Z feat(vision-enrichment): P3b — heading-prefix re-embed writer + wiring + flag/version
b0e8e5d59 2026-09-14T14:21:27Z feat(vision-enrichment): P3a — heading-prefix re-embed work-list resolver (pure)
e384d1594 2026-09-14T14:14:43Z feat(vision-enrichment): P2-4b — abstain metric + A/B + read-only eval endpoint
c658bb3d3 2026-09-14T13:46:08Z feat(vision-enrichment): P2-4a — abstain-candidate gold service + export harness
75cd382fe 2026-09-14T08:21:13Z feat(vision-enrichment): P2-3a — wire residual-VLM lane + VLM-scoped version SSoT
f37bdfc80 2026-09-14T07:36:12Z feat(enrichment): P2-2 — residual-VLM abstain-lane adjudicator (§3c)
8abf5e6c8 2026-09-14T07:09:36Z feat(enrichment): P2-1 — deterministic abstain-candidate extraction (§3c input)
9eae0be43 2026-09-13T21:15:13Z feat(enrichment): slice 5e-2 — ex-member stamp cleanup (completes §5 "rewrite child artifact_group_id")
73dc1b725 2026-09-13T20:23:06Z fix(enrichment): 2 Pyright static-correctness fixes in this session's code
d1c053431 2026-09-13T19:43:50Z feat(enrichment): slice 5e — remint GC + single-flight (P1 lifecycle complete)
a33c3d706 2026-09-13T15:50:37Z feat(enrichment): slice 5d-2 — GROUP display_img_id panel stitch
aae700b0a 2026-09-13T08:53:14Z feat(enrichment): slice 5d — vision-authoritative GROUP writer (F1 late pool)
8dbce8d64 2026-09-12T20:14:12Z feat(enrichment): slice 5c-2 — ordinary GROUP point writer + member stamp
ad9ebbc5e 2026-09-12T16:53:35Z feat(enrichment): slice 5b-2a — doc-scoped readers exclude tier1 GROUP points
8c3d9847b 2026-09-12T15:13:28Z feat(enrichment): slice 3b-3c — §3b skip filter (transparent, structural, no wordlist)
f5edd146f 2026-09-12T14:57:27Z feat(enrichment): slice 3b-3b — §3b grouping predicate (deterministic, no wordlists)
78043dccb 2026-09-12T14:36:21Z feat(enrichment): slice 3b-3a — §3a/§3b reading-order chunk loader + ungrouped gates
c4d6f3426 2026-09-12T10:38:18Z feat(enrichment): slice 3b-2 — §4 per-doc queueing + skip-queue + reparse-stale
43b4a46c5 2026-09-12T08:29:30Z feat(enrichment): slice 3a — cancel/stop/abandon/purge are enrichment-safe
c049bc4e4 2026-09-11T12:09:19Z feat(enrichment): slice 2 — §3a parse-time reading-order walk (additive, Docling-only)
3de698bfc 2026-09-11T07:53:20Z feat(enrichment): slice 1 — artifact_enrichment task-type wiring + stub handler (RFC §4)
bab693a97 2026-09-11T06:40:35Z refactor(wiki): remove the persist_wiki_pages dead cluster (completes run_wiki removal)
48f6cbf27 2026-09-10T10:35:53+08:00 fix(embedding): preserve zero filename embedding weight (#19397)
44eb12d4b 2026-09-09T16:07:21Z refactor(wiki): remove dead run_wiki orchestrator (superseded by run_wiki_incremental)
19acb019d 2026-09-09T15:54:04+08:00 fix: report incremental wiki map errors (#19422)
fd9f9e7f6 2026-09-07T21:12:50+08:00 feat(parser): add MonkeyOCRv2-Parsing support (#18887)
38230c45d 2026-09-07T19:30:33+08:00 feat(llm): forward OpenAI user on embedding and parse requests (#19065)
f8b0a1de1 2026-09-07T14:25:15+08:00 Refactor: update dataset API should not have ext (#19272)
27faeae98 2026-09-05T11:01:42+08:00 fix(task): refresh stale embedding model config (#18089)
b2aed7da2 2026-09-04T18:11:25Z fix(vision): preserve structural context and canonical companion wiring
0692b21a7 2026-09-04T16:25:29Z fix: restore durable correctness history and coherent vision indexing
48239dc4d 2026-09-04T12:14:49Z fix: preserve fork behavior across 0.27.1 integration
2476e2fbf 2026-09-04T17:05:22+08:00 feat: configure knowledge compilation runtime settings (#19254)
ebb217423 2026-09-04T15:40:34+08:00 fix(parser): decode non-UTF-8 document text (#19253)
447f87d79 2026-09-04T11:17:56+08:00 feat: adapt knowledge compilation concurrency (#19156)
bab0de076 2026-09-03T11:58:04Z merge: integrate upstream v0.27.1 fork-authoritatively
4bb522d11 2026-09-03T17:16:37+08:00 fix(rag): unify parser_config delimiter defaults on a single constant (#19058)
6ed4970d6 2026-09-03T14:51:22+08:00 fix(pdf): make _table_transformer_job honor TABLE_AUTO_ROTATE by default (#16079)
51da97784 2026-09-03T11:15:58+08:00 Refactor: get rid of graphrag and raptor during task creation (#19194)
bfccb5177 2026-09-03T10:40:29+08:00 Stop splitting resume documents into per-page parsing tasks (#18713)
d94396ff9 2026-09-01T14:59:29+08:00 Fix 2 continuous images, the first image got lost (#19083)
b225b8ec6 2026-08-31T16:45:21+08:00 Fix: pipeline with compilation + transfomer (extrator) does not work (#19045)
61298397f 2026-08-29T23:56:57+08:00 feat: locate Excel citation sources in document preview (#18853)
703287738 2026-08-28T21:23:28+08:00 Fix: pass the kb id to the wiki page insert-error warning (#18985)
4b5aacf6d 2026-08-27T16:14:12+08:00 Fix: parse pdf in chat (#18860)
48c6c5445 2026-08-27T12:18:18+08:00 Fix the naive parser treating an empty upload as a missing binary (#18826)
5b3a66fd8 2026-08-26T20:12:41+08:00 fix(mineru): Fix MinerU Rendering Stability, Error Visibility, and Code Block Parsing Issues (#18617)
f98a5383f 2026-08-26T15:45:16+08:00 fix(naive): route misconfigured MinerU PDFs to by_mineru instead of by_plaintext (#17114) (#18762)
bed9cc5a4 2026-08-26T15:41:53+08:00 fix: inherit document status when inserting chunks (#18610)
16642140f 2026-08-26T15:39:36+08:00 Fix: find_codec discards confident encoding detection and returns a garbage codec (#15793)
cea05abed 2026-08-25T13:56:57+08:00 fix(svr): distinguish empty-docs from missing-template in wiki empty-eligibility message (#18691)
7cb4e30e1 2026-08-24T20:37:31+08:00 fix(task_executor): cap extracted important_kwd terms to ES keyword limit (#17512)
c12abf3f7 2026-08-24T11:56:05+08:00 Remove three no-op self-assignments (#18652)
169822105 2026-08-21T09:58:26+08:00 Fix knowledge compilation to use pipeline LLM instead of default tenant LLM (#18572)
ab40c9011 2026-08-20T11:50:27+08:00 fix: avoid quadratic dedup in RAG merge paths (#18135)
9e913c3fb 2026-08-19T16:33:51+08:00 Fix empty Markdown document parsing (#18503)
b27623a0c 2026-08-19T09:52:20+08:00 feat(MinerU):Add support for MinerU table and image chunk classification (#16703)
858f882d2 2026-08-18T19:29:25+08:00 Fix task time is incorrect (#18453)
2a132d281 2026-08-18T16:06:30+08:00 Fix parent chunk with extra newline (#18426)
75f737de6 2026-08-18T13:27:04+08:00 Refactor: make page number readable (#18409)
344bd4d57 2026-08-18T13:06:13+08:00 Fix: correct chunk order for non‑PDF documents (#18412)
2368c5468 2026-08-18T11:54:55+08:00 Fix: handle title and truncate document preview by sentence (#18407)
d02723ca7 2026-08-18T09:53:11+08:00 feat: Gaussdb adaptation (#17703)
e778517e9 2026-08-17T22:25:03Z fix(vision): keep table headers with the table and expose the grounder output cap
c6ba54bc7 2026-08-16T09:25:51+08:00 fix: stop three recurring errors on doc delete (#17685) (#17686)
554fb1133 2026-08-14T22:26:57+08:00 Search in navigation tree & store graph content in nav_doc (#18303)
024c35f08 2026-08-14T20:11:55+08:00 fix: track wiki chunk changes incrementally (#18285)
15a63bc15 2026-08-14T13:45:14+08:00 fix: exclude disabled documents from wiki compilation (#18261)
a4e819504 2026-08-13T19:03:24+08:00 feat: support entity and topic wiki modes (#18216)
649b631ca 2026-08-12T19:12:39+08:00 fix: improve incremental wiki compilation (#18164)
3e4a1fa88 2026-08-12T09:37:25+08:00 Add doc_name for compilation generated chunk (#18126)
75363af54 2026-08-11T20:38:24+08:00 fix(mistral): honor dataset language in figure prompts (#18021)
0cfd8f41e 2026-08-11T20:13:04+08:00 fix: improve incremental wiki compilation (#18130)
15ab2b3ee 2026-08-11T09:49:22+08:00 Fix: update tree when delete skill node (#18063)
6f50e478e 2026-08-10T17:50:34+08:00 fix: exclude disabled documents from dataset structures (#18041)
c0582b8e1 2026-08-10T13:52:49+08:00 fix: handle disabled documents in dataset structures (#18033)
99110c2df 2026-08-08T15:53:16+08:00 chore(rag/app): remove stray debug print() calls (#17943)
4b4a6e72f 2026-08-07T21:55:07+08:00 fix(chunker): unify TokenChunker merge and strip coord tags in Python JSON path (#18002)
8379165c1 2026-08-06T16:49:50+08:00 fix: record generated wiki page versions (#17931)
97f9ae589 2026-08-06T13:24:27+08:00 refa: unify wiki example naming (#17910)
d16b2556a 2026-08-06T09:41:57+08:00 fix: split wiki template instruction and example (#17891)
cf13082a1 2026-08-05T21:50:28+08:00 Revert "feat: Go knowledge compiler with scheduler-driven dataset compilation" (#17897)
14b943a04 2026-08-05T20:00:42+08:00 feat: Go knowledge compiler with scheduler-driven dataset compilation (#17881)
502921159 2026-08-05T19:27:17+08:00 fix: use updated RAPTOR options for skill generation (#17859)
b7966c98f 2026-08-05T18:40:10+08:00 fix: honor dataset language across VisionFigureParser paths (#17227)
9b05e5c67 2026-08-05T11:50:07+08:00 Fix: delimiter is chunk boundary, drop token_size atom-split (OVER_CAP default) (#17808)
72c36c20d 2026-08-04T18:55:51Z fix(graphrag): wire typed workers and durable pause
197b142ce 2026-08-04T14:16:39+08:00 feat(serenedb): add SereneDB doc-store engine (Go + Python connectors) (#17375)
1d141aff1 2026-08-03T19:15:44+08:00 fix: optimize dataflow indexing and logs (#17737)
3e7cfbe05 2026-08-03T17:46:50+08:00 refa: simplify RAPTOR tree clustering and configuration (#17614)
3b4a96d42 2026-08-03T16:03:17+08:00 Refactor: refine wiki plan procedure. (#17579)
51af9e2ea 2026-08-03T15:52:23+08:00 Fix: set chunk_num before set_progress, avoid race condition (#17724)
d4ceeee4e 2026-08-02T17:07:14+08:00 refactor(nlp): collapse 6 delimiter-parser implementations into one canonical helper (#17383) (#17387)
c342964a7 2026-08-01T21:01:42Z Unblock KB-level builds on disabled docs; encode oversized inputs on CPU
deb3d0c20 2026-08-01T22:48:51+08:00 fix(chunker): enforce strict chunk_token_num cap on .txt / PDF / email paths (#17203)
776b9371f 2026-07-31T22:59:12+08:00 fix(nlp): drop dead `re.I` from delimiter finditer calls (#17386)
922fc75b3 2026-07-31T14:27:27Z fix: a metadata write that fails must never be reported as success
44e13d1cb 2026-07-31T13:33:30+08:00 feat: add LLM-guided semantic rechunking for knowledge compilation (#17546)
3f8a3dfcf 2026-07-30T18:39:01+08:00 Feat: Compilation benefit naive rag. (#17555)
9bb037271 2026-07-30T11:06:16+08:00 Refact: Rename "artifact_" to "wiki_". (#17553)
3a4a115af 2026-07-29T18:15:36Z fix(metadata): enforce the declared schema on the model's answer, and serialise every metadata write
1b98f23fd 2026-07-29T11:37:28Z Rejoin gleaned extraction responses, and bound stream silence
48a3280ea 2026-07-29T18:23:51+08:00 Refactor: merge dataset scope graph. (#17526)
8d1eff6ea 2026-07-29T09:34:52+08:00 Fix: resolve model_id to model before judge parse method (#17493)
b8bb2297f 2026-07-28T16:00:52+08:00 Fix Markdown parser, the table should be inside chunk (#17477)
08332501a 2026-07-24T21:07:48+08:00 feat: add Mistral OCR (/v1/ocr) as a document parser; fix "Can't find model" mis-tag (#5782, #7075) (#17057)
742837ce5 2026-07-24T18:00:43+08:00 Feat: Add graph keyword search and fix dataset synthesizing issue. (#17342)
2ba7cceca 2026-07-24T17:48:27+08:00 fix: stabilize knowledge compilation navigation updates (#17345)
ff163764b 2026-07-24T12:21:42+08:00 Fix: tencent model in python conf (#17337)
cd9db94da 2026-07-24T11:20:06+08:00 fix(deepdoc): guard docling crop against missing page images (#17147)
85a66bff5 2026-07-23T20:29:52Z Harden indexing controls and multilingual OCR
08e5d9c6b 2026-07-23T21:43:56+08:00 Fix infinity for compilation (#17313)
3e4c6dfc0 2026-07-23T18:39:16+08:00 Feat: refine the tree navigation during compilations (#17140)
d4a8c91f3 2026-07-23T17:49:13+08:00 refa: improve tree clustering (#17285)
285f3e4c7 2026-07-23T09:56:51+08:00 refa: optimize wiki compilation concurrency (#17192)
f45f03a01 2026-07-20T20:02:41+08:00 Add Go service/handler tests for API contract parity (#16905)
90da82749 2026-07-19T05:34:14Z feat(visual-graph): slice 6b — budgeted semantic text–vision edges
a7b193d77 2026-07-18T18:22:33+08:00 fix: align pdf table structure coordinates (#17016)
9889db6c8 2026-07-18T02:54:34Z feat(visual-graph): slices 2-5 + live-verified build; review fixes; invariant #51 extended
982b9c7b2 2026-07-18T00:36:25+08:00 fix(deepdoc): recover word boundaries for non-Latin scripts; skip OCR fallback the recogniser can't serve (#16958)
22cc7a23e 2026-07-17T10:57:08Z feat(visual-graph): slice 1a — figure nodes + pixel-native edges, task-wired (not yet live-verified)
99a77a574 2026-07-16T13:41:46+08:00 fix(metadata): discover ES fields after sparse table chunks (#16949)
81361c210 2026-07-16T12:23:03+08:00 fix(mineru): thread page_from/page_to into MinerU API request (#16957)
5c96fa51f 2026-07-16T09:29:09+08:00 fix(docling): detect chunked response by shape, not request payload (#16921)
2223a514d 2026-07-15T18:33:51+08:00 Fix cancel ingest task, it will be stilling running and show internal server error (#836) (#16945)
4391e0388 2026-07-15T16:24:35+08:00 refa: optimize knowledge compilation concurrency (#16933)
d9eb8d263 2026-07-13T11:12:43Z Merge upstream v0.26.4 into integrate/vision-rag-main-2026-06-15
d70dec00b 2026-07-13T10:41:36Z fix(evidence): split the prompt representation from the wire representation; stop scoring markup
3bfad1f00 2026-07-13T16:42:55+08:00 fix: correct model type mappings and improve system setting persistence (#16501)
75c116ba2 2026-07-10T15:39:17Z fix(models): canonical vision model refs + docling formula 4-tuple regression
cc9463955 2026-07-09T14:52:41+08:00 Fix: get_by_id (#16765)
6a77523bf 2026-07-09T14:02:08+08:00 refa: resolve tenant model refs consistently (#16744)
b9ed0773e 2026-07-09T12:02:19+08:00 Fix naive chunking for windows (#16767)
1430d0e43 2026-07-09T10:19:10+08:00 Fix: provider name (#16733)
2c59d07bd 2026-07-08T20:08:14+08:00 Feat: add wiki folder (#16749)
c8d1b21ae 2026-07-08T19:06:54+08:00 Fix Build-in metadata not working (#788) (#16748)
0ae5961e1 2026-07-08T09:47:29+08:00 Feat: v0.27.0 model provider (#16604)
705754ea8 2026-07-07T18:09:05+08:00 Fix PageIndex is not working (#16704)
2de594032 2026-07-07T17:02:04+08:00 Fix cannot run raptor (#16694)
c82fecc1b 2026-07-06T17:26:53Z fix(rebase): restore RAPTOR dispatch, Zod budget-mode, test-gate; add pin guard
d8cefcf05 2026-07-06T23:39:56+08:00 feat: add native Dutch language support for BM25 tokenization (#14140)
4b2749a51 2026-07-06T14:09:39Z Merge origin/main (v0.26.2) into vision-rag branch
52f985f43 2026-07-06T19:02:25+08:00 Refactor: Remove redundant functions. (#16671)
1909c696b 2026-07-06T07:46:01Z fix(vision): external-review hardening — full cancel cleanup, cancel polls in ladders, EPUB resource caps
d607b55c2 2026-07-06T13:02:58+08:00 fix(nlp): prevent dotted-number cross-references from being classified as headings in Laws chunker (#16626)
534a3a7fa 2026-07-06T11:17:46+08:00 fix: Docling parser extracts mathematical formulas (#16645)
1c4bfcaf4 2026-07-05T08:52:23Z feat(parse): EPUB embedded images are extracted, never discarded (user directive)
1d8e67722 2026-07-03T20:10:32Z fix(vision): prefix-halving for single texts that cannot fit encoder headroom
2b9c83dd7 2026-07-03T18:58:16Z fix(vision): batch-splitting on persistent embedding failures (deterministic OOM batches)
96666b27f 2026-07-03T18:12:42Z fix(vision): transient-error retry in the ACTIVE embedding path (task_executor_refactor)
4348c38d4 2026-07-03T17:44:51Z feat(vision): R5 leg 2 — docling element labels + visual-block gating for structural units
243d215d7 2026-07-03T10:43:02Z feat(vision): R5 leg 1 — naive+PDF chunks carry parser source blocks (boundary-preserving)
706fa4e87 2026-07-03T18:22:29+08:00 Feat: add gbrain compile template for session/memory data (#16613)
6a4b9be42 2026-07-03T12:53:39+08:00 Refactor: reformat all code for lefthook using ruff and gofmt (#16585)
62f94cd59 2026-07-02T23:22:07+08:00 Feat: Add knowledge compilation workflows (#16515)
a703688f4 2026-07-02T13:12:46Z fix(vision): queue-side reuse gate; settle purge owns row deletion (leg d, rev 2)
50c2b0ba7 2026-07-02T11:48:50Z perf(ingest): page-scope docling converts — ~70x parse speedup per task (R0)
9725b6b56 2026-07-01T20:36:44Z feat(vision): per-doc skip-vision opt-out + vision-only all-or-nothing ingest
400476f0b 2026-07-01T13:29:28+08:00 Feat: SoMark (#16482)
5569c348b 2026-06-30T08:53:07Z Merge upstream v0.26.2 (origin/main, 90 commits) into vision-rag branch
5d4cb85e7 2026-06-29T12:00:35Z refactor(deepdoc): seam docling page-index shift into one helper (Tier-1 Cycle 1)
f0f10b609 2026-06-29T09:45:17+08:00 Fix: UserFillUp interactive forms not working in agent explore mode (#14589)
3a829fb6d 2026-06-26T20:15:25+08:00 Fix VLM PDF parser only parse first 12 pages, and default page range for PDF files align with backend (#16394)
985e3c1db 2026-06-26T16:11:54+08:00 Fix document progress not set to fail when embedding model error (#16381)
c8a55ce26 2026-06-26T07:18:32Z fix(docling): shift absolute page index to the relative slice in crop (paged tasks)
b0c450459 2026-06-25T15:49:53Z Merge upstream main (120 commits) into vision-rag branch
c7052f4dd 2026-06-25T20:07:09+08:00 fix(rag/nlp): treat string input as one phrase in is_english (#16308)
e8bb534b9 2026-06-25T19:19:38+08:00 fix: naive_merge splits oversized sections and counts overlap tokens correctly (#15802)
1b2da645c 2026-06-24T13:22:57+08:00 fix: deduplicate markdown table chunks (#16143)
14565b289 2026-06-24T13:16:16+08:00 Fix: docx parsing raises ValueError on 'Heading' styles (#16284)
8b33238e9 2026-06-18T06:27:32Z Merge origin/main (v0.26.1, +74 commits incl. Go port) into vision-rag branch
fe46244d3 2026-06-17T09:33:53+08:00 fix: paginate non-DeepDOC PDF parsing tasks to prevent OOM (#16106)
17e3aad7a 2026-06-16T20:11:45+08:00 Revert "fix: paginate non-DeepDOC PDF parsing tasks to prevent OOM" (#16104)
d2a18d5c4 2026-06-16T20:07:19+08:00 fix: paginate non-DeepDOC PDF parsing tasks to prevent OOM (#15951)
6bfaa3f21 2026-06-16T18:54:55+08:00 Fix: SSRF in markdown parser remote image fetch (#15438)
fdd54b7fa 2026-06-15T16:14:53Z Merge origin/main (e3cb86d54, +100 commits) into vision-rag-phase1
7355db183 2026-06-10T17:44:50+08:00 Fix: model list (#15905)
478c9846a 2026-06-10T14:59:57+08:00 Fix: model list (#15860)
f4ee10b87 2026-06-10T06:42:33Z Merge feat/vision-rag-phase1 onto upstream 87b8062df (completed provider-instance system)
9aa81e7ca 2026-06-10T13:04:13+08:00 Fix paddle ocr / minerU cannot add (#15858)
c1496ffd4 2026-06-09T17:47:48+08:00 fix: propagate memory tenant id in task collect (#15837)
f2aadd387 2026-06-08T20:25:23+08:00 Fix: is_english() returns False for any list argument (broken language detection) (#15489)
d9a04ef70 2026-06-08T19:08:23+08:00 fix: support auto mode in table parser document metadata aggregation (#15780)
93c643527 2026-06-08T10:47:12Z fix(vision): fix circular import in task_handler via lazy import
abc230e3d 2026-06-08T09:51:09Z fix(rebase): remove orphaned import with unclosed parenthesis
210887557 2026-06-08T09:45:21Z fix: restore vision chat settings save and vision ingestion
5db1b296f 2026-06-04T13:42:58+08:00 fix: fall back from empty Docling native chunks (#15601)
b36314699 2026-06-03T17:18:31+08:00 refactor: overhaul task executor with layered architecture and comprehensive test suite (#15471)
ff5971448 2026-06-03T10:49:28+08:00 [Fix] naive: force-merge short markdown headers to prevent separate chunks (#15488)
ae2f0cd7f 2026-05-30T13:11:38Z rebase: upstream #14394 merge — kb_app/chunk_app removed, knowledge.ts consolidated into dataset.ts, chunk_api vision lifecycle parity, rebase prompt hot spots updated
48a1ab541 2026-05-30T13:09:54Z Harden Docling invalid PDF handling
b2255d940 2026-05-30T13:09:54Z Lift landscape PDF orientation detection to all local parsing engines
900edf015 2026-05-30T13:09:54Z Add landscape PDF orientation detection for docling parser and vision rendering
9c5efc51d 2026-05-30T13:09:03Z fix: preserve multimodal evidence in vision answers
e595c2b13 2026-05-30T13:08:54Z fix: batch vision encoding and align Docling page ranges
61e5670ff 2026-05-30T13:08:54Z refactor: decouple symbol detection from core ingestion and query pipeline
615f5d6cc 2026-05-30T13:08:54Z wip: symbol recognition cross-page accumulation + empty image fix (backup)
7e05aa98e 2026-05-30T13:08:54Z feat: symbol recognition pipeline + model validation fixes
898db8613 2026-05-30T13:08:54Z fix: parsers must not report progress=1.0 before embedding/indexing
8b8d0c7dc 2026-05-30T13:08:47Z fix: harden vision parsing resilience and wire lifecycle cleanup
dc4b82523 2026-05-29T17:39:41+08:00 Feat: tenant llm provider (#14595)
f0cb7a544 2026-05-27T21:54:17+08:00 Refactor: Task Executor (#15154)
04bdb4190 2026-05-22T11:46:38+08:00 Fix: guard missing task language (#15136)
f58e0b3ec 2026-05-19T16:08:10+08:00 Feat: VLM image descriptions in MinerU parser (#14869) (#14946)
cb606e1c3 2026-05-15T14:19:41+08:00 fix: correct attribute name typo model_speciess to model_species (#13929)
3c4d1da98 2026-05-11T10:06:04+08:00 Feature/table parser column roles (#13710)
1d114f034 2026-05-07T15:03:08+08:00 Allow more task logs for #14617 (#14624)
38f6484e9 2026-05-06T15:00:55+08:00 Fix OpenDataLoader naive parsing by normalizing `@OpenDataLoader` and filtering unsupported parser kwargs (#14581)
907587243 2026-04-30T11:55:02+08:00 Fix: Manual/Naive outline tuple unpack crash (#14518)
c446c403d 2026-04-27T16:52:43+08:00 perf: lazy img_np loading and chunked parse_into_bboxes for large PDFs (#14385)
2846a9399 2026-04-27T14:57:20+08:00 Fix: Remove hardcoded page limits causing parsing failures on large PDFs (>300 pages) (#14382)
0d87cecae 2026-04-27T11:57:06+08:00 feat: persist PDF bookmark outline as document metadata (#13287)
78188ce9e 2026-04-25T00:33:02+08:00 Feat: add OpenDataLoader PDF parser backend (#14058) (#14097)
eeb89d604 2026-04-24T19:03:19+08:00 feat: route docling parsing through native chunking endpoints (#14218)
27329b40e 2026-04-10T10:03:44+08:00 Refact: refact on parser structure (#14012)
b7744e053 2026-04-09T17:44:13+08:00 fix: support dense_vector from ES fields response (ES 9.x compatibility) (#13972)
424aee5be 2026-04-07T13:05:39+08:00 fix: correct typos in code comments, docstrings and docs (#13931)
69264b3a7 2026-04-03T19:26:45+08:00 Feat: Refact pipeline (#13826)
d32967eda 2026-03-23T21:24:40+08:00 refactor: let excel use lazy image loader (#13558)
60ad32a0c 2026-03-17T20:14:06+08:00 Feat: support epub parsing (#13650)
f6b06fab7 2026-03-12T18:02:12+08:00 Fix: allow document parsing status recovery after transient errors (#13341)
eda7835d4 2026-03-12T17:49:02+08:00 Fix: image pdf in ingestion pipeline (#13563)
387b0b27c 2026-03-12T17:09:03+08:00 feat(parser): support external Docling server via DOCLING_SERVER_URL (#13527)
d0ca388be 2026-03-11T10:00:07+08:00 Refa: implement unified lazy image loading for Docx parsers (qa/manual) (#13329)
292a1a856 2026-03-10T11:20:31+08:00 fix: detect and fallback garbled PDF text to OCR (#13366) (#13404)
