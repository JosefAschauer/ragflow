# Gate SV slice SV-a — tokenizer language adapter in index mode, 2026-10-11

Plan: `gate_sv_plan_v2.md` (SV-a) + `gate_sv_plan_v2_1.md` (N2, N3, N6, N8); review `review_gate_sv_plan_v2.md`.
Repo HEAD `7045ed246` (branch `spike/go-qdrant-rc1`, SV-b landed in `0c32b2550`); uncommitted. P1
(`/home/jo/rf/ragflow_p1`, HEAD `a2d347baf`) read only through `git --no-optional-locks grep/show`.

## Outcome

Index mode sets the tokenizer language the fork's process holds after chunking the task, once, before
`embed_chunks`: one named adapter, `canonical_index.set_task_language(ctx, modules["rag_tokenizer"])` =
`rag_tokenizer.tokenizer.set_language(ctx.language)`. On German rows, the lab's index path now writes the
`text_lexical` vector in German (today), and the text sparse attach tokenises in German (written from SV-c on).
Without the adapter both fall back to English. The query worker has no adapter: the fork's query path sets no
language, so queries are stemmed in English. A pin covers that. No Go file changed.

## Call order (production's path, N2)

Production runs the refactored executor: `TE_RUN_MODE` defaults to `"0"` →
`TaskManager.run_refactored_task` (P1 HEAD `rag/svr/task_executor.py:3270, 3280, 3284`; vendored `:3269, 3279,
3283`). The refactored executor calls no `set_language`. Its only setter is the parser it calls:

| step | P1 HEAD `a2d347baf` | vendored (`d0cfeec38`) |
|---|---|---|
| chunking | `task_handler.py:960` `build_chunks` → `chunk_service.build_chunks` → `chunk_builder.py:111` `lang=ctx.language` | same lines (blobs equal, below) |
| parser | `rag/app/naive.py:1162` `lang = lang or "Chinese"`; `:1182` `title_tks` tokenised before any setter (N8); `:1314, 1336, 1534, 1564` `tokenize_table/tokenize_chunks(…, language=lang)` | same |
| setter | `rag/nlp/__init__.py:427` (`tokenize`), `:1123` (`_apply_table_artifact_metadata`) | same |
| embed | `task_handler.py:988` `embed_chunks` (attach at the end, inv-171) | same |
| TOC thread | `:1005` `_build_toc` (tokenises, sets nothing) | same |
| insert | `:1018` `insert_chunks` → `_make_point` → `build_text_lexical_vector` | same |
| vision | `:1044` `run_vision_sidecar` (no text-lexical vector, no setter; its unit `content_ltks` are tokenised at vendored `task_executor.py:816, 855, 1315` in the language the process holds — the task's, after the adapter, as in production; not pinned by a test) | same |
| TOC insert | `:1064` `_process_toc_thread`, `:1067` `insert_toc_chunk` | same |

Lab index mode (`vision_sidecar/canonical_index.py`): `:769` `set_task_language(ctx, modules["rag_tokenizer"])` →
`:776` `embed_chunks` → `:782` TOC thread → `:787` `insert_chunks` → vision → `_process_toc_thread`/`insert_toc_chunk`. The adapter
runs after the empty-chunks return: the fork embeds nothing for an empty range.

Byte equality, P1 HEAD vs. vendor (sha256 prefix): `rag/nlp/__init__.py` `4b9b577e2d7a`;
`task_executor_refactor/chunk_builder.py` `d6dffe9e08f5`; `task_context.py` `90bfbf145d3d`;
`task_handler.py` `226dab5ecf1c`; `embedding_service.py` `4b28bee76092`; `rag/app/naive.py` `b49f20f7d887`.
Setters at P1 HEAD (`git grep set_language`, non-test): `rag/app/{qa.py:303, resume.py:2510, tag.py:50}`,
`rag/nlp/__init__.py:427, 1123`, legacy `rag/svr/task_executor.py:1816, 2224, 2508, 2888`. None in
`task_executor_refactor/`. `rag.nlp.tokenize` itself sets the language. In the refactored executor only
`artifact_enrichment.py` calls it (`:947, 1588, 1755`). That is a separate task type (`task_handler.py:242`),
which index mode does not run.

The tokenizer (infinity `rag_tokenizer.py`; the lab runtime copy is byte-equal to `ragflow_p1/.venv`'s):
`__init__` sets English (`:122-124`, Snowball English + WordNet). `set_language` (`:158-187`) changes the
stemmer only for a key of `_SNOWBALL_LANGUAGE_MAP` (`:48-66`). For any other language it keeps the current
state. `_normalize_token` stems only ASCII tokens (`:386-397`).

## Behaviour

- `ctx.language` is `TaskContext.language` (`task_context.py:363-365`), the same property `chunk_builder.py:111`
  passes. The task carries the dataset's language: Go builds it once per range (`forkTask`,
  `internal/ingestion/forkrun/runner.go:643-652`, `"language": stringValue(in.KB.Language)`). The same task map
  goes to canonical mode and to index mode (`runner.go:293, 294, 301`).
- Supported language (German, Dutch, …): stemmed in that language, as in production.
- Unsupported language (Chinese, Japanese, Korean, …): `set_language` keeps the process state. In production
  that is the previous task's language. A lab index process is fresh, so it stays English. Recorded as a fork-defect
  candidate, an addition to F-Q-15 (`fork_defects_for_production.md`). The lab and production can differ here
  only after a non-English task in the same production executor. All production datasets are English (review
  N5), so this is dormant.
- Absent language: `TaskContext` defaults to "Chinese", the same no-op. In the lab it cannot happen: canonical mode
  refuses a task without a non-empty string language (`canonical.py:128`), and Go sends that same task to index
  mode. Index mode itself checks the language only for vision ranges (`canonical_index.py:190`). That check is
  unchanged; no new refusal was added.
- Bounds (N8): `title_tks`/`title_sm_tks` are tokenised before the first setter (`naive.py:1182`). Lab
  canonical mode tokenises them in English (fresh process); production uses the previous task's language
  (F-Q-15). The outcome for non-English documents excludes them. The adapter changes how
  `text_lexical` re-tokenises the stored title tokens, not how the title tokens were stemmed.

## Query worker (N3)

The fork's query path calls no `set_language` (vendored setter inventory above; none in `rag/nlp/query.py`,
`search.py`, `text_lexical.py`, `sparse_vector.py`, `api/`, `common/`). The worker adds none
(`canonical_query.py`). Production and the lab therefore stem queries in English. No adapter is needed. F-Q-14 already
records the ingest/query asymmetry.

## Tests

Command (lab image, as SV-b): `scratchpad/sidecar-test.sh <modules>` =
`docker run --rm --network none --volumes-from ragflow-go-app-ingestor-1 --user 0:1000 --cap-drop ALL
--security-opt no-new-privileges --tmpfs /tmp -w /sidecar --entrypoint /lab-python/bin/python
ragflow-go-lab-app:local -B -m unittest …`. Logs: session scratchpad `sva/`.

New `vision_sidecar/test_canonical_index_language.py`:
- `SetterTests` (any runtime): the adapter is the sidecar's only `set_language` (`canonical_index.py`, exactly one,
  with `ctx.language`); on the stub fork (`test_canonical_index_vision.stub_fork`, whose `Ctx` now carries
  `language` and whose modules now carry a recording `rag_tokenizer`) the language is set once, to the task's,
  before `embed`, and not at all for a range without chunks; the vendored setters are exactly `{rag/app/qa.py: 1, resume.py: 1, tag.py: 1,
  rag/nlp/__init__.py: 2, rag/svr/task_executor.py: 4}`; in `task_executor_refactor/` only
  `artifact_enrichment.py` calls `rag.nlp.tokenize`.
- `LanguageAdapterTests` (lab runtime). A fixture process runs the fork's own `rag.nlp.tokenize(…,
  language="German")` on two ASCII German sentences (title first, as `naive.py:1182`) and encodes the expected
  `sparse` (`TokenSparseEmbeddingModel` over `sparse_source_text`) and `text_lexical`
  (`build_text_lexical_vector`) vectors under German and under English. A fresh index process
  (`isolate("index")`, `load_index_modules`) runs the real `index()` three times in order: language "Chinese",
  then "German", then none. Only the embedding model (fixed dense vectors), the gateway and the store are
  stand-ins. The store's insert builds the fork's own points (`_make_point`, `include_text_lexical=True`).
  The attach is given `TokenSparseEmbeddingModel` (production's 2**32 triple), because index mode has no text
  sparse config until SV-c. Pins:
  - the fixture is German and its vectors differ by language: `kind` vs `kinder` for sparse; for
    `text_lexical`, `ergebnis`/`ergebni`, `kenntnis`/`kenntni`, `uns`/`un` (the stored German stems re-stem
    differently in English, N6);
  - a fresh index process tokenises English;
  - the language is German when `embed_chunks` starts and at insert;
  - `sparse` equals the German encoding (`test_sparse_follows_the_task_language`);
  - `text_lexical` equals the German encoding (`test_text_lexical_follows_the_task_language`);
  - "Chinese" in a fresh process gives English vectors; a task without a language after the German one keeps
    German (the fork's process-state rule).
- `test_canonical_query.py`: `QueryWorkerTests.test_the_query_tokenises_in_english_whatever_the_datasets_language`
  sends a retrieve whose dataset row has `language: "German"` and the question "Kinder spielten" to the long-lived
  worker. The S2 sparse prefetch carries the English stems (`kinder`, `spielten`) and none of the German
  ones. Its in-suite negative control is `QueryLanguageMutationTests` (launcher flag `mutate:language` sets the
  worker's tokenizer to German after `configure`): the same request then carries the German stems.

Results:
- `test_canonical_index_language` (lab runtime, unmutated copy M0 of the final tree): `Ran 12 tests in 89.710s` /
  `OK`. On the host the lab-runtime class is skipped (7 skips); the host's `test_canonical_index` has one
  host-only failure (`test_endpoint_allowlist_admits_a_name_httpx_resolves_as_bytes`, host httpx import), which
  passes in the lab runtime.
- The two query tests (lab runtime): `Ran 2 tests in 48.762s` / `OK`.
- Full sidecar suite: see "Suite" below.

## Mutations

Each mutation runs on a fresh copy of `vision_sidecar/` mounted at `/sidecar` (same image and the same lab
mounts, read-only). The live bind mount was never changed. Harness `sva/mutrun.sh` + `sva/mutate.py`. M0 (the
unmutated copy) passes: `Ran 12 tests in 89.710s` / `OK`. Logs `sva/mut2-*.log` (final tree; M1-M4) and
`sva/mut-Q1_*.log`, `sva/mut-V1_*.log`.

| mutation | failed (of `test_canonical_index_language`, 12) | passed that matter |
|---|---|---|
| M1 adapter call removed | sparse, text_lexical, set-before-embedding, absent-keeps-previous, stub set-once (5) | — |
| M2 adapter moved after `embed_chunks` | sparse, set-before-embedding, stub set-once (3) | text_lexical passes: the insert follows |
| M3 adapter sets "English" | sparse, text_lexical, set-before-embedding, absent, only-setter, stub set-once (6) | — |
| M4 English set again after `embed_chunks` | text_lexical, set-before-embedding (at insert), absent, only-setter, stub set-once (5) | sparse passes |
| Q1 `canonical_query.py` sets the first dataset's language per request | `test_the_query_tokenises_in_english…`, `test_the_adapter_is_the_only_setter_in_the_sidecar` (2 of 5 run) | T1 golden passes |
| V1 a `set_language` added to vendored `embedding_service.py` (host, `SetterTests`) | `test_the_vendored_setters_are…` (1 of 3) | — |

M2 and M4 separate the two vectors (N6): each vector's pin fails when only that vector's tokenisation loses
the language.

## Suite

Lab runtime, all 17 sidecar modules (`test_auth_goldens test_canonical test_canonical_admit test_canonical_index
test_canonical_index_chat test_canonical_index_language test_canonical_index_toc test_canonical_index_vision
test_canonical_plan test_canonical_query test_canonical_validate test_chat_stub test_fork_settings_golden
test_form_goldens test_retrieval_goldens test_vendor test_vendored_inv171`), final tree: `Ran 408 tests in
1185.215s` / `OK (skipped=2)` (`sva/suite.log`). The order-pollution error SV-b recorded did not recur in this run.
`test_retrieval_goldens` (whose generator calls `index()`) regenerates the committed Q1 goldens unchanged.

A first full run (`sva/suite-run1.log`, `Ran 406`, `FAILED (failures=23, errors=6)`) used the first version of
the adapter, which imported `rag.nlp.rag_tokenizer` itself. That run showed stub drift: the unit-tier stub fork of
`test_canonical_index_vision` (used by the `_chat`, `_toc` and `_vision` flow tests) had no `TaskContext.language`
(`AttributeError: 'Ctx' object has no attribute 'language'`). Fix: the tokenizer module now comes from
`load_index_modules` (`canonical_bootstrap.py`, `("rag_tokenizer", "rag.nlp.rag_tokenizer")`, origin-checked like
the other fork modules) and is passed to the adapter. The stub fork gained `Ctx.language` (TaskContext's default
"Chinese") and a recording tokenizer.

## Deviations

1. The brief says "the ingestor must be recreated after this build". There is no build: no Go file changed, and
   `vision_sidecar/` is the ingestor's live read-only mount. Each index call is a fresh child process that reads
   `canonical_index.py`, so the adapter applies to the next fork-profile parse without a restart. The adapter is
   therefore already live in the lab, uncommitted. If the diff is rejected, restoring `canonical_index.py` is
   what reverts the lab; no container action is needed. SV-b's open
   item still stands: restart `ragflow-go-app-ingestor-1` before the next fork-profile parse if its runner was
   built with the pre-SV-b manifest.
2. The sparse pin observes the attach with the encoder given directly to `embedding_utils`
   (`get_sparse_embedding_model`), not through `settings.QDRANT`. SV-c makes the triple the index call's own and
   adds the vector oracle over lab points (`gate_sv_plan_v2.md` Oracles).
3. Pins live in a new module, `test_canonical_index_language.py`, so the suite command needs it added. SV-b's
   `test_vendored_inv171` had the same need.
4. No Go test was added. Go already sends the language (`runner.go:648`), so per the brief it was only
   verified.

5. No ledger checkpoint was written (`go_migration_execution.md`), because the brief's Record list does not name
   it. Besides the brief's records, `vision_sidecar/CANONICAL.md` (index-mode order paragraph) gained one
   sentence about the adapter.

## Files

`vision_sidecar/canonical_index.py` (adapter + call + `__all__`), `vision_sidecar/canonical_bootstrap.py`
(`rag_tokenizer` in `load_index_modules`), `vision_sidecar/test_canonical_index_vision.py` (stub fork:
`Ctx.language`, recording tokenizer), `vision_sidecar/test_canonical_index_language.py` (new), `vision_sidecar/test_canonical_query.py` (English-query pin, `mutate:language` control),
`vision_sidecar/CANONICAL.md`, `docs/develop/go_lab_rebase_prompt.md` (L13 SV-a amendment),
`docs/develop/audits/fork_defects_for_production.md` (F-Q-15 addition), this report.

## Open

- No Go test pins that the index request's task carries `in.KB.Language`. The runtime guards are
  canonical mode's refusal of an empty language (`canonical.py:128`) for every range, and index mode's
  (`canonical_index.py:190`) for vision ranges.
- `title_tks` stays outside the outcome claim for non-English documents (N8, F-Q-15).
- German behaviour cannot be compared with production: no production dataset is non-English (review N5).
- SV-c (+SV-d) adds the text sparse config for the whole index call. The sparse vector written at ingest then
  follows this adapter.

## Review (gpt-6.1-sol, 2026-10-11): SHIP; three Lows fixed by the main session
Record: `scratchpad/sv/review_sv_a.md`. (1) The vision step's unit `content_ltks` also follow the adapter (as in
production); named in CANONICAL.md, L13 and the call-order table, not pinned. (2) The refactored-executor pin's
regex widened to the `tokenize_*` helpers and `nlp.`-qualified calls (rag_tokenizer.tokenize excluded); `SetterTests`
re-run on the host: 5 OK. (3) Header HEAD corrected.
