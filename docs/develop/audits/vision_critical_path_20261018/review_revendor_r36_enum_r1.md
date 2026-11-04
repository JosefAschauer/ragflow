# Review: revendor_r36_enumeration.md (r1)
Reviewer: codex gpt-6-astra (profile: default) + main-reviewer verification and own pass. Codex left tree untouched.

## Blockers
B1 RC-12(c) vision leaves do NOT get the clause. fork 22bb64331 rag/nlp/search.py:581 (_vision_branch_candidates)
   builds its own condition: _exclude_navigation_points(_exclude_group_points({vision_context_only_b})) -- no
   _exclude_structure_graph_rows. Only Dealer.retrieval :2728 (text req) adds it. Enum §3 :166-168 + step 2 put the flag
   on visionSearchLeaf ("text and vision leaves alike") -> as written, every vision retrieval (shapes.go:723,746,780)
   refused. Fix: flag on textSearchLeaf + documentScrollLeaf only; vision cells pin the clause's absence.
   S16 INFERRED -> VERIFIED: search.py:1766-1768 zero-hit retry reuses `filters`.
B2 (codex) O2 premise false: SideEffectDenied is BaseException (vision_sidecar/canonical.py:40); fork
   compiled_expansion.py:297-300 catches Exception only; knowledgebase_service.get_structure_published :126 reads
   cls.model.structure_published -> MaskedColumn.__get__ raises (canonical_answer.py:120-121). KB-wide compiled
   expansion turn fails, no fallback. Enum :169, :181-186, :285-286.
B3 (codex) validator route digest: canonical_validate.py:71-72 pins update_document d9321ced...; target = 9542bc5905d5...
   (recomputed with the same _segment rule; all other 14 pinned definitions unchanged). check_routes :177-180 ->
   route_drift at worker start. Missing from §5/§6.
Confirmed enum blockers: task_executor merge (merged :1365 _build_vision_units(task,binary,chunks), :1431-1434 use
   report/progress_callback); adjudicator arity (fork artifact_enrichment.py:1208 6 positional vs canonical_enrich.py:522).
   checkMustNot refusal (shapes.go:520-547; fork qdrant_conn.py:594-595 list -> MatchAny in must_not).

## Should-fix
S1 (codex) generator wrap "update_document parser_config write" (gen_fork_settings_golden.py:513) has no reparse_needed;
   target document_api.py write block now has `if not reparse_needed:` -> NameError in fixtures.
S2 RC-59 "no gap" is data-safety only: lab PATCH reset during enrichment -> GuardForkDocuments refuses "busy ... stop any
   running parse and retry" (forkrun/purge.go:298-302), Go stop does not cancel enrichment; fork stops the run and proceeds.
S3 RC-67 port condition list misses `chunk_method and doc.pipeline_id` (same method on pipeline doc); Go
   chunkMethodSteps document.go:540-542 resets there. Key on "plan has a StepReset"; add the cell.
S4 O1 omits the eval consequence: lab excludes kg entity/relation rows at available_int 1 that prod still ranks until 229
   deploys -> lab-vs-prod comparisons on imported TCM diverge (SUSPECTED: whether such rows carry doc_id and are imported
   by TextFilter selection.go:44-46).

## Nits
N1 NameError is caught by run_vision_sidecar's except (merged :1837) -> progress -1 "Vision indexing failed: name 'report'
   is not defined"; gate 8 must grep the progress text, not only tracebacks.
N2 O6: prod deployed RC-40 on 11-01; importer copies prod payload indexes (importer.go:972-976); check payload_schema first.
N3 Deploy: quiesce enrichment sweep before ff-merging into the live-mounted vision_sidecar (SUSPECTED).
N4 labdata drop entry is safe before prod migrates: drop() just marks used (columns.go:162-166).

## Added after the advisor pass
- RC-41 reach VERIFIED: no `handle_task` reference in vision_sidecar/canonical_*.py or lab_imports.py.
- warn_if_structure_exclusion_unexpressed: DOC_ENGINE is a plain env string (vendor common/settings.py:172); the lab sets
  DOC_ENGINE_QDRANT=True directly (canonical_index.py:521, canonical_query.py:609). Any string is safe: no crash, at
  most one misleading warning per process if the value is outside the engine set.
- B3: the validator runs update_document only up to UpdateDocumentReq(**req) (canonical_validate.py:58-65); the RC-59 and
  RC-67 statements come after that cut, so the fix is a reviewed digest bump. NAME_NULL_MESSAGE is still present in the target.
