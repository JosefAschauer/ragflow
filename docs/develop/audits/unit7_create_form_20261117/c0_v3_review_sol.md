Reviewer: codex gpt-6.1-sol (profile: default). Scope fce66b6f2..7964937da. Findings 1-5 spot-checked by the invoking agent against the cited lines (ListByDocIDs has no non-test caller; ListNavChildren -> ListChildren; ES WithTrackTotalHits(true) at chunk.go:1764; D3 amendment lacks a C1-C3/D1 effect qualifier).

## Impact checked

Reviewed `lab/u7-create-forms` at `7964937da`. Ran CodeGraph `impact`, `callers`, and `callees` for `Search`, `ListByDocIDs`, `SearchRequest`/`KbIDs`, `SearchResult`/`Total`, and `MatchTextExpr`/`Fields`. Checked interface dispatch against source; Serena confirmed `structureNodeLoader`’s caller and found no references to `ListByDocIDs`.

Five verified defects:

1. **UNIT:** D1/U0 · **Severity:** Medium · **VERDICT:** FIX — remove superseded coordinator requirements.  
   **REASON:** The design still mandates table-parser refusals and pins D1m/D1n despite the decision dropping default 5. It also presents gaps 7/8 as awaiting a decision already supplied.  
   **EVIDENCE:** [design.md:652](/home/jo/rf/ragflow_go-u7/docs/develop/audits/unit7_create_form_20261117/design.md:652), [design.md:870](/home/jo/rf/ragflow_go-u7/docs/develop/audits/unit7_create_form_20261117/design.md:870), [design.md:949](/home/jo/rf/ragflow_go-u7/docs/develop/audits/unit7_create_form_20261117/design.md:949), [rebase prompt:2091](/home/jo/rf/ragflow_go-u7/docs/develop/go_lab_rebase_prompt.md:2091).  
   **SCOPE:** Remove default-5 bullets, associated consequences and D1m/D1n; record gaps 7/8 as settled refusals sharing one per-field-indexing follow-up. **VERIFIED.**

2. **UNIT:** C0/U4/C3 · **Severity:** Medium · **VERDICT:** FIX — U4 targets an unused path.  
   **REASON:** `list_chunks` never calls `ListByDocIDs`. Its live two-pass implementation already reaches `Search` without regexp support. Changing `ListByDocIDs` would not affect the tool. The proposed “paged to the end” change also leaves the live `fetchScoped` path’s single-window truncation unchanged.  
   **EVIDENCE:** Incorrect resolution at [design.md:462](/home/jo/rf/ragflow_go-u7/docs/develop/audits/unit7_create_form_20261117/design.md:462); actual interface at [tool_list_chunks.go:83](/home/jo/rf/ragflow_go-u7/internal/agentic_rag/tool_list_chunks.go:83), delegation at [grep_service.go:171](/home/jo/rf/ragflow_go-u7/internal/agentic_rag/grep_service.go:171), fallback and truncation at [grep_service.go:290](/home/jo/rf/ragflow_go-u7/internal/agentic_rag/grep_service.go:290).  
   **SCOPE:** Correct C0’s reachability claim, U4 resolution, C3 assignment and pins. **VERIFIED.**

3. **UNIT:** C0/U1/C3 · **Severity:** Medium · **VERDICT:** FIX — navigation gate misses a live entry.  
   **REASON:** The design says `ListClusters` serves both navigation APIs and places the keyword gate there. `ListNavChildren` instead calls `ListChildren`, which independently constructs the refused text-field set. That entry would reach the connector despite the promised entry refusal.  
   **EVIDENCE:** [design.md:500](/home/jo/rf/ragflow_go-u7/docs/develop/audits/unit7_create_form_20261117/design.md:500), [dataset_artifact_service.go:998](/home/jo/rf/ragflow_go-u7/internal/service/dataset_artifact_service.go:998), [datasetnav.go:227](/home/jo/rf/ragflow_go-u7/internal/service/nlp/datasetnav.go:227).  
   **SCOPE:** Enumerate and gate keyword-bearing `ListChildren` calls; give F4h separate cluster/children cells. **VERIFIED.**

4. **UNIT:** U0/D3 · **Severity:** Low · **VERDICT:** FIX — missing activation qualifier.  
   **REASON:** The D3 amendment describes upstream datasets being served by `ChunkStore` without saying this becomes effective with C1–C3/D1. Unlike the other amendments, it can be read as describing HEAD.  
   **EVIDENCE:** [fork_predicate_design.md:176](/home/jo/rf/ragflow_go-u7/docs/develop/audits/seam_audit_20261114/fork_predicate_design.md:176).  
   **SCOPE:** Add the future-effect qualification and retain the current premise until implementation lands. **VERIFIED.**

5. **UNIT:** U8 · **Severity:** Low · **VERDICT:** FIX — incorrect Elasticsearch counting limitation.  
   **REASON:** The exact lexical-count resolution is coherent, but the accompanying claim that Elasticsearch stops at its default counting limit is false for this implementation: ordinary searches explicitly request exact totals.  
   **EVIDENCE:** [design.md:446](/home/jo/rf/ragflow_go-u7/docs/develop/audits/unit7_create_form_20261117/design.md:446), [chunk.go:1764](/home/jo/rf/ragflow_go-u7/internal/engine/elasticsearch/chunk.go:1764).  
   **SCOPE:** Remove the claimed default-limit divergence; retain U8’s exact-total rule. **VERIFIED.**

C0 broadly covers the requested shape categories, but the U1 entry coverage and U4 reachability claims prevent accepting its completeness statement unchanged. U2, U3’s dataset-ID threading, U5’s refusal propagation, and U7’s ignored `min_score` agree with the inspected source.

U6’s raw-cosine choice is explicit and internally consistent. Elasticsearch’s rescaled cosine score is documented, so that deviation can now be stated as confirmed rather than recalled. [Elastic documentation](https://www.elastic.co/guide/en/elasticsearch/reference/8.19/dense-vector.html).

The committed logs support **G1–G4 PASS**: minimum-count widening, IDF/no-IDF comparison, threshold removal, ID restriction removal, and vectorless-point readback are present. G5 is measured. No live probes or tests were rerun; no tracked files changed.

**ACCEPT WITH FIXES**
