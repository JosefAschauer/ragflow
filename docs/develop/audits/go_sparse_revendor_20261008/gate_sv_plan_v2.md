# Gate SV — re-vendor inv-171, text sparse at ingest, tokenizer language (plan v2, 2026-10-08)

Supersedes v1 after review round 1 (`review_gate_sv_plan_v1.md`: DO NOT SHIP; direction confirmed — one commit, no
hidden dependency, the whole-call flag changes nothing else on the index path; findings 1–13). Finding 2/9 re-verified
by the main session: the fork sets the tokenizer language per task (`rag/nlp/__init__.py:427` in `tokenize`,
`task_executor.py:1815, 2887`) and in production that process-global state carries into embedding and `text_lexical`;
lab index mode is a separate process that never sets it (English stemming always). Operator decision: re-vendor
`d0cfeec38`.

## Outcome
Lab ingestion writes the text sparse and `text_lexical` vectors production writes for the same rows, in the task's
language; the TOC point's re-encoded sparse vector is admitted; the query worker ranks lab-ingested datasets with the
sparse leg.

## Slices (order matters: SV-d with or before SV-c, finding 7)
- **SV-b re-vendor (runtime no-op, lands first).** 11 files from committed blobs of `d0cfeec38` by the vendor tool's
  verified update action: the 9 code files and the 2 allowlisted tests (`test_embedding_service.py` changed,
  `test_text_sparse_inv171.py` new) (finding 1). Fork docs not vendored. Manifest `source_head` → `d0cfeec38`; record
  `revendor_inv171_map.md`. Provenance pins updated in the same commit (finding 8): `runner_test.go:31,246`,
  `fork_redelivery_test.go:121,188`, `fork_canonical_docling_outline.json`, `q1_retrieval_goldens.json` (regenerate).
  The commit's `verify_vision_rebase.sh` pins (not allowlisted) get a lab sidecar test running the two vendored test
  files.
- **SV-a language adapter (fixes landed Gate D code, finding 2/9).** Index mode sets
  `rag_tokenizer.tokenizer.set_language(task["language"])` before the index call's embedding step, exactly as the
  fork's process state would be after chunking that task (the last `set_language` the fork makes for the task; read
  the call order in the vendored executor and pin it). One adapter, named; it fixes `text_lexical` (today) and token
  sparse (after SV-c). Pin with a German or Dutch document (stemming differs from English); English/Chinese prove
  nothing. Query worker: the fork's query path sets the language per query where it tokenizes (inventory); verify it
  needs no adapter, pin either way. L13 amended.
- **SV-d TOC gateway rule (with or before SV-c).** The TOC point equals its source row in every field and vector except
  `sparse`, which is admitted **by shape** (the fork's sparse format; non-empty when the TOC row's sparse source text
  is non-empty) and must **differ** from the source row's inherited sparse vector; exact equality to the encoder is
  proven by the sidecar pin and the vector oracle (finding 4). No Go port of the encoder: it needs the whole tokenizer
  (huqie dictionary, stemmers, lemmatiser, language state), and L13 already forbids porting the sibling
  `build_text_lexical_vector` (finding 3). Re-capture `fork_toc_upserts.json`, `toc_cases.json`,
  `go_toc_index_result.json` with the fixed fork; re-run Gate T acceptance 2 (finding 7). L28 amended.
- **SV-c index mode text sparse config.** `settings.DOC_ENGINE_QDRANT = True` and the QDRANT triple for the whole index
  call; the `vision_engine` flip and the `qdrant_sparse_config` refusal removed (one path); `CANONICAL.md:174` and the
  L25 adapter text updated (finding 11). One source for the triple (finding 12): the Go config
  (`fork_sidecar.qdrant_text_sparse`, defaults pinned to production's `service_conf.yaml:51-53`) is sent in the index
  request and in the query worker's start frame; a sidecar test pins that both modes reject any other value and a Go
  test pins the defaults. Facts add the two other `settings.QDRANT` readers (`qdrant_conn.py:67, 349`; no behaviour
  change).
- **SV-e lab data.** Datasets ingested before SV keep empty sparse vectors: re-run the acceptance datasets the later
  gates use (lab stack only); no migration of lab data otherwise (finding 13).

## Oracles (findings 5, 6, 10)
- **Vector oracle (exact, primary):** read lab points back with their vectors and re-encode `sparse_source_text(payload)`
  and `text_lexical` with the vendored encoder under the task's language in the lab runtime — the fork's own
  `migrate_text_sparse_space.py --verify` check — for an English, a German and a Docling multi-page document; every
  point equal. D6 stays the payload oracle (it cannot see vectors).
- **Production comparison (bounded):** the document production parsed with `d0cfeec38` (named in the record when
  chosen; production read-only): parse the same file in the lab with that dataset's config; pair points by content,
  positions and ordinal (document and chunk ids differ by construction), ordinary text rows only, LLM-produced fields
  excluded; compare sparse vectors, claiming exactness only where the language state is known (English dataset;
  production's concurrency and migration language behaviour below).
- Fork-defect candidates (finding 10), recorded: the inv-169 migration and `--verify` never call `set_language` (always
  English); unsupported languages keep the previous task's language; up to 5 concurrent tasks share one tokenizer
  (suspected).
- Query worker (acceptance 4): driven through `vision_sidecar/test_canonical_query.py`'s harness against a lab-ingested
  dataset re-run after SV-c: hybrid queries return sparse-leg candidates.

## Acceptance
Unit/sidecar tests for each slice, mutation-checked; vendored inv-171 tests pass in the lab runtime; vector oracle EQUAL
for the three documents; Gate T acceptance 2 EQUAL with re-captured fixtures; production comparison report; review
gpt-6.1-sol on this plan and each slice diff.

## Invariants
L1 exception for `d0cfeec38` (per-commit operator decision). L13 (language adapter; text sparse config), L25 (no vision
flip), L28 (TOC sparse by shape, differs from source). F-Q-3 marked fixed in production and the lab.
