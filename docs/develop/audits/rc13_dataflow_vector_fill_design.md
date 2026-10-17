# RC-13 — per-row vector fill for dataflow chunks (design, 2026-10-17)

Register: `docs/develop/production_bug_register.md` RC-13. Pre-existing fork defect; the lab carries the vendored copy
under `vision_sidecar/vendor/` (bind-mounted live into the lab app containers; lab reach today: none, the lab does not
run dataflow through the sidecar). Production stays untouched.

## Impact checked

- Tools: CodeGraph `callers` on every symbol below, after the root `.gitignore` gained `!/vision_sidecar/vendor/`
  (CodeGraph's built-in default ignore drops any `vendor/` directory unless a gitignore negates it; its
  `codegraph.json` `include` cannot override the defaults). Serena cannot see this tree: the project runs only the Go
  language server, whose adapter ignores directories named `vendor`. Grep cross-checked the instance call that
  CodeGraph does not resolve: `task_handler.py:343` constructs `DataflowService` and calls `run_dataflow`.
- Callers: legacy `run_dataflow` ← `do_handle_task` (`task_executor.py:2892`); `embed_dataflow_chunks` ← legacy
  `run_dataflow` only; `_embed_chunks` ← `DataflowService.run_dataflow` and pin B15; `Tokenizer._embedding` ←
  `Tokenizer._invoke` and B15; `prepare_texts_for_dataflow_embedding` ← `_embed_chunks` and four vendored tests in
  `test/unit_test/rag/svr/task_executor_refactor/test_embedding_utils.py` (its behaviour does not change).
- Writers of `q_<dim>_vec` on a dataflow chunk:
  - W1 flow `Tokenizer._embedding` (`vendor/rag/flow/tokenizer/tokenizer.py:89`, attaches at :126). It skips a row
    when its `fields` text is empty or only table tags, or when `dataflow_chunk_takes_vectors` is false.
  - W2 `DataflowService._embed_chunks` (`vendor/rag/svr/task_executor_refactor/dataflow_service.py:258`), the only
    caller `run_dataflow` (:146-150).
  - W3 `embed_dataflow_chunks` (`vendor/rag/svr/task_executor.py:2209`), the only caller legacy `run_dataflow`
    (:2321-2343).
  - Remover: `Compiler._formalize_rechunked_chunks` (`vendor/rag/flow/compiler/compiler.py:178`) drops the vectors
    of every rechunked group (all output rows are vector-less, so it does not create a mixed batch).
- Gates (the defect): `dataflow_service.py:146` and `task_executor.py:2322` call W2/W3 only when no chunk of the
  batch has a `q_*_vec` key (all or nothing).
- Guard that fails the batch: `QdrantConnection._make_point` (`vendor/rag/utils/qdrant_conn.py:905/908`,
  `missing_dense_vector`). A chunk row without evidence text that carries a vector raises
  `unexpected_text_vector` (:885-887). Neither guard changes in this design.
- Text selectors: `EmbeddingUtils.prepare_texts_for_dataflow_embedding` (`embedding_utils.py:128`, used by W2:
  `questions or summary or text or content_with_weight or ""`). W3 has its own selector
  (`task_executor.py:2222`, `o.get("questions", o.get("summary", o.get("text")))`), which yields `None` for a row
  without those keys, and then `truncate(None)` raises TypeError.
- Tests that reach the changed code: `vision_sidecar/test_prodbug_index_writers.py` B15 (:547-656) and the mutants
  M42/M44/M45/M48/M48b in `vision_sidecar/harness/q1e3_prodbug_mutation_check.py` (:451-470). The vendored
  `test/unit_test/rag/svr/task_executor_refactor/test_dataflow_service.py` mocks `_embed_chunks` with chunks that
  carry no vector (`{"text": "Hello"}`), so the new gate still calls it there.

## Change

1. `embedding_utils.py`: one rule for both executors,
   `dataflow_chunks_to_embed(chunks)`: the chunks with `dataflow_chunk_takes_vectors(c)` and no `q_\d+_vec` key.
2. `dataflow_service.py`: `run_dataflow` drops its batch gate and always calls `_embed_chunks`. `_embed_chunks`
   takes and returns the **full** batch (the caller reassigns `chunks` from it). Inside its existing try it first
   computes `dataflow_chunks_to_embed(chunks)`; when that is empty it returns `(chunks, token_consumption)` before
   any progress message or model construction; otherwise it encodes exactly those rows and attaches their vectors
   (its own `embedded` list is replaced by the helper).
3. `task_executor.py`: legacy `run_dataflow` moves the gate inside the existing try (so an exception from the stored
   view, e.g. non-string `questions`, stays a caught embedding error as it is in the refactored path) and makes it
   "`dataflow_chunks_to_embed(chunks)` is non-empty". `embed_dataflow_chunks` takes the full batch, encodes
   `dataflow_chunks_to_embed(chunks)` and takes its texts from `EmbeddingUtils.prepare_texts_for_dataflow_embedding`
   (W3's own selector is deleted, as is the now unused `dataflow_chunk_takes_vectors` import).
4. Pins and mutants in step with the code: M42 and M45 lose their anchors (the `embedded = [...]` lines go). They are
   replaced by one mutant on the takes-vectors clause of `dataflow_chunks_to_embed`, which both executors' pins
   must kill. B15 (`test_prodbug_index_writers.py:651`) asserts the legacy module uses the shared
   `dataflow_chunks_to_embed`, not the `dataflow_chunk_takes_vectors` import.
5. Records: `lab_change` reasons of the three files + `register: ["PB-3", "RC-13"]`; manifest sha256/bytes; RC-13
   register entry (status plus the production fix to carry over).

What it does not change:
- the tokenizer's own skip (W1 stays as the fork has it; the executor fills behind it);
- the store guards;
- the legacy path's sparse vectors for rows W1 already embedded (none before, none after);
- mother rows (`chunk_service.py:336-404`, legacy `task_executor.py` ~2785-2814): they still carry no vector and fail
  with `missing_dense_vector`. That is RC-11, separate. B17 inserts processed child rows only.

Title weighting, a new effect (assumption, operator may override): W1 mixes a title vector with
`filename_embd_weight` (default 0.1); W2/W3 never did. Before, one batch was uniform: all rows title-mixed (W1) or
none (executor). After, one document can hold both: W1 rows mixed, filled rows not. Same model and dimension, so the
store is fine, but scoring within the document is no longer uniform. The design keeps the fill without a title mix:
the executors have no tokenizer parameters, and only the rows that failed before are affected. The alternative is
to apply the title weight in the fill.

## Input shapes × paths (one pin per cell; W2 = refactored executor, W3 = legacy)

| # | Chunk reaching the executor | Batch has another row with a vector? | Before (W2 / W3) | After (W2 / W3) |
|---|---|---|---|---|
| S1 | takes vectors, has `q_*_vec` (W1 embedded it) | yes | kept / kept | kept, not re-encoded (encode call count) |
| S2a | `{"text": "", "summary": "S"}` + content_ltks (corpus `d`) | yes | missing_dense_vector / same | encoded "S", inserts |
| S2b | `{"text": "<td></td>", "questions": "Why?"}` (corpus `e`) | yes | missing_dense_vector / same | encoded "Why?", inserts |
| S2c | json row, empty text, no content_ltks | yes | missing_dense_vector / same | encoded, inserts |
| S2d | embedding-only row with text `<td></td>`, no content_ltks | yes | missing_dense_vector / same | encoded, inserts |
| S3 | takes vectors, no vector | no | encoded / encoded | encoded / encoded (unchanged) |
| S4 | chunk row without evidence text (corpus `b`, `i`) | either | not encoded, stored `{}` | unchanged |
| S5 | takes vectors, no questions/summary/text (`{"content_with_weight": "x"}`, `{"answer": 42}`) | no | encodes "x"/"" / TypeError | both encode the same text, insert |
| S5b | `{"questions": "", "text": "T"}` or `{"summary": "", "text": "T"}` (key present, empty) | either | encodes "T" / encodes "" | both encode "T" (W3 takes the shared `or` chain) |
| S6 | every row has a vector or does not take one | — | W2/W3 skipped when a vector existed; ran with 0 texts when none did | returns before progress or model construction; legacy no longer records `vector_size` 0 (nothing reads it) |
| S7 | chunk row without evidence text that already carries a `q_*_vec` | — | `unexpected_text_vector` | unchanged (the fill never adds or removes vectors on rows that have one) |
| S8 | a row with a `q_*_vec` of another dimension | yes | kept | kept, not re-encoded (unchanged) |
| S9 | non-string `questions` (list/number) without `question_tks` | — | W2: caught embedding error; W3: AttributeError raised after the gate, inside the try | both: caught embedding error (the gate runs inside each try) |
| S10 | list `text` (markdown/text/html normalization, or list text in chunks/json) | — | fails inside the try (suspected TypeError in `truncate`, not run) | unchanged |

Pins: B17 in `test_prodbug_index_writers.py` runs the whole B15 corpus through W1 (as B15 does), then through each
executor's vector step and processing, and inserts **every** child row (closing the gap the 2026-10-16 review named:
B15 inserts only b/h/j). S5, S5b, S6 and S9 get their own cells for both executors; S7/S8 one cell each.
Mutants: restore the batch gate in each executor (2), drop the `q_*_vec` exclusion from `dataflow_chunks_to_embed`
(S1/S8 re-encode), drop its takes-vectors clause (replaces M42/M45), restore W3's selector (S5, S5b).

## Found while reading, out of scope (to register, not fixed here)

- Non-string chunk inputs: list `text` (from the markdown/text/html normalization in both executors, or list text
  inside chunks/json output) reaches `truncate` and `dataflow_chunk_content` stores `str(list)`; list or numeric
  `questions` raise in `.split` (`embedding_utils.py:53`) or, with `question_tks` set, reach `truncate`. Pre-existing;
  the `truncate(list)` TypeError is suspected, not run (tiktoken did not import on the host); to check in the lab
  image.
- The dataflow selector (`prepare_texts_for_dataflow_embedding`, `embedding_utils.py:145`) takes `questions` first
  even when they are markup only, while the PB-3 rule (`chunk_embedding_text`, `string_utils.py:134-147`) skips
  markup-only questions: `{"questions": "<td></td>", "text": "Real"}` takes a vector because of its content but is
  encoded from "<td></td>". Pre-existing in W2; this design extends the selector to W3.

## Production fix to record in the register

An adaptation for the fork (`rag/svr/task_executor_refactor/{embedding_utils,dataflow_service}.py`,
`rag/svr/task_executor.py`), not a copy:
- The fork has no `dataflow_chunk_takes_vectors` (it comes from PB-3 remedy B): the fork rule is "no `q_*_vec` key"
  alone. Without PB-3 the fork then encodes rows without evidence text (as "" or markup), as it already does when it
  embeds a whole batch.
- The fork's legacy embedding is inline in `run_dataflow` (gate ~2284, selector `o["text"]` at 2304, which raises
  KeyError, not TypeError); there is no `embed_dataflow_chunks`. Both fork executors select, assert the count and
  attach over all chunks, so selection, count assertion and attachment move to the subset together.
- The refactored gate is at `dataflow_service.py:147`. Line references at commit time.
