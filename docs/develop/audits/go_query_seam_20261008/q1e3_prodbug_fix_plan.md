# Gate Q1-e3: fix plan for three production-code bugs (F-Q-19, F-Q-20, F-Q-21) — PLAN v3 (implemented; see q1e3_prodbug_fix_report.md)

- Source: the Q1-e3 full matrix, run `r20261013t200939` (`q1e_report.md`, section "Failures, with proposed F-Q
  entries").
- Branch `spike/go-qdrant-rc1`.
  - v1 was written at `c9ba8311d`.
  - v2 answers `review_q1e3_prodbug_fix_plan.md` (reviewed at `ba036d966`; in-model verdict ACCEPT-WITH-FIXES, Codex
    REWORK).
- Operator rules applied:
  - production-code bugs found while porting are fixed in the lab and registered in
    `docs/develop/production_bug_register.md` (2026-10-12);
  - F-Q-21 is fixed in this slice (2026-10-14);
  - the imported music, Psychology and TCM data is not modified;
  - production (`/home/jo/rf/ragflow_p1` and its containers) stays read-only.
- Status: plan only. Nothing in the repository was changed except this file.
- Every measurement below was read-only, run under `timeout`, and printed no secrets:
  - Qdrant scroll/count/query;
  - `docker exec` into `jina-reranker-m0` (Python introspection only, `HF_HUB_OFFLINE=1`);
  - `docker exec` into the lab api container.

## Implementation notes (2026-10-14; details in `q1e3_prodbug_fix_report.md`)

Where the implementation differs from the text below, this list wins:
- **The F-Q-19 audit lives in the store.**
  - The P4 replay transform writes its audit into the T4H store entry of each transformed `/score` request (`fq19`:
    removed, dropped_by_lab, index_map, untouched_key, transformed_key, bound). That per-case JSON is in the store
    (`<STORE_ROOT>/T4H…/<case>.json`), and `q1e_prodbug.fq19_row` reads it.
  - No separate `fq19_transform.json` file is written.
- **The shared synonym golden** is `vision_sidecar/testdata/synonym_order_golden.json`, because the lab runtime mounts
  only `vision_sidecar/`. The Go test reads it from there.
- **The F-Q-21 clause fixture** is `vision_sidecar/testdata/fq21_unembedded_clause.json`, the exact qdrant-client wire
  bytes, captured from a live client request in the lab image.
- **Lowercasing.** The Go `Synsets` traversal matches NLTK's order but keeps the synset lemma's case (`Inner_Light`,
  `Set`). The Go lookup lower-cases the head word as NLTK names synsets; mutant Z6b pins it.
- **Placement in `llm_service.py`.** `LLMBundle.image_refusal` sits after the class's line-anchored usage sites, so
  the production harness's vendored assertions (`q1e_prod_retrieval.VENDORED_ASSERTIONS`, line numbers 229-380) keep
  holding.
- **Harness pins** are in `test_q1e3_prodbug.py`, mutated by `harness/q1e3_prodbug_mutation_check.py host`. The
  vendored and Go mutants run through the same tool (`lab`, `go`).
- **The recorded gateway fixture** `internal/forkquery/testdata/recorded_requests.json` was re-recorded from the
  worker, not derived. Every body equals the earlier recording except the appended clause (50 leaves).

## v3 amendments (review v2 findings → changes; `review_q1e3_prodbug_fix_plan_v2.md`)

| finding | change in v3 |
|---|---|
| **V2-1** no-OCR position | A refused candidate without OCR takes the existing no-payload branch and lands at the **end of the reranked block in RRF order, ahead of `rrf_tail`**, the same as today's no-text/no-image candidate (`search.py` final sort, 2202-2210). T6 pins that placement. The misleading comment at search.py:2087 ("leave at original position") is corrected in the same change. |
| **V2-2** no-OCR case in P4 | Not equalisable in P4 without changing production code: production sends the document as text `""` and expects N scores, while the lab sends N-1. The transform still removes the image part and, when the remaining text is empty, records the document as `dropped_by_lab` in an original→transformed index map in `fq19_transform.json` and T4H. `fq19_row` then gives the case the explicit outcome **`incomparable`** with its reason (never `passed`, never vacuous). It is listed in the report and counts against the full verdict unless an operator ruling says otherwise. A transform test plants a no-OCR refused document between two valid ones. The planned 25 cases do not hit it: `psy-q7-r1`'s two offenders both have OCR. |
| **V2-3** S16 binding | `downstream_fq21_s16` requires the scroll's filter to equal the triggering query's normalised filter, with the F-Q-21 clause stripped, so `must`/`must_not` are otherwise identical. Each S16 binds to exactly one triggering query, and a second S16 for the same trigger is refused. N7 variants cover a narrower doc set, a dropped exclusion, and a duplicate. |
| **V2-4** oracle materialisation | `vendor/` is built from the manifest's file set only: git blobs at HEAD, or the `fork_sha256` blob for the lab-changed files. No ignored files such as `__pycache__`. Each lab-changed entry's `bytes` and `sha256` are restored, and `dependencies` are restored to the fork closure. The "exactly the changed files plus manifest" test is scoped to tracked sources. |
| **V2-5** non-doc_id zero-hit retry | When the filtered query returns `total == 0` without `doc_id`, the lab fires a second similarity query (`question(min_match=0.1)`, similarity 0.17, `search.py:1571-1583`). Production does not fire it when it had predicate-only answers. It is a lab-only unpaired text `points/query` and **fails** gate (a). Accepted because it needs every above-threshold text candidate of a query to be a predicate row. None of the 25 cases' P1 text answers in `r20261013t200939` was predicate-only, and a failure is loud. Stated in §3.6. |
| **V2-6** pairing | S16 candidates, identified by the V2-3 binding, are taken out of the differing multisets **before** positional pairing. The rest is paired as today. An N7 variant adds a second, downstream-different scroll. |
| **V2-7** aggregation | `gate_a_qdrant`'s outcome is `downstream` when every pair is `downstream` or `downstream_fq21_s16`. The major-12 rule (P4 `a_qdrant_p4` must pass) applies to both. |
| **V2-8** seed per phase | The seed and `seed_probe` are recorded per production phase (P2 and P4 each start their own harness container). `fq20_row` uses P4's. |

## v2 amendments (review findings → changes)

| finding | change in v2 | where |
|---|---|---|
| **R-1** `a_qdrant_p4` cannot pass with the clause | One normaliser, `fq21_normalise`. It strips exactly one admitted clause per text dense/sparse leaf of the lab's text-collection `points/query` bodies, by textual removal, so raw-byte comparison keeps holding, followed by a structural check. It is applied to the lab entries before **both** `gate_a_qdrant` calls (P2 and P4). Since `input_attribution`'s `inputs()` reads the same normalised entries, its multiset is normalised too. The stripped count per case is recorded as the F-Q-21 row's evidence. `derive-lf` uses the same helper. Pins: P4 with the clause passes; a second differing byte fails; a second or a different clause is not stripped. | §3.3, §3.4, §5.2 |
| **R-2** downstream effects in P2 | Gate (a) first normalises, then runs the existing attribution unchanged. That way `downstream` (gated by `a_qdrant_p4`) covers neighbour, group and S25 bodies. A new attribution covers an unpaired **lab-only S16** scroll, `downstream_fq21_s16`, judged from the L/P stores. The V3 label is `fq21_s16`. Each rule has a test and a mutant. | §3.3, §3.4, §5.2 |
| **R-3** predicate ≠ defect predicate | The predicate now follows `chunk_embedding_text`. It is a nested `must_not`: empty `content_with_weight` **and** `question_kwd` empty **and** `artifact_label` empty or `""`. Re-measured on both stores (same sets as v1's clause today). Markup-only content also resolves to `"None"`, and a Qdrant payload condition cannot express `strip_markup`. One such row exists (the same point on both sides). It is a stated limit with a data gate, together with whitespace-only content and blank questions. The Go gateway admits exactly the nested clause. | §3.1, §3.2, §3.3 |
| **R-4** content rewrite and refusal | Dropped the `_make_point` rewrite and the Go refusal. Whitespace-only rows are now counted: in `insert()` and `update()`; at the Go index gateway, which logs and counts and never refuses; and in a whitespace-only data gate. `update()` can produce the case (chunk edits); the data gate is the backstop for every writer. | §3.2, §3.3 |
| **R-5** empty-text `/score` documents | The refusal check moves to `search.py`, where the PIL image and the image id are at hand, through `rerank_mdl.image_refusal(image)`. That is a model method on `JinaRerank`, passed through `LLMBundle`. A refused candidate **without** OCR text takes the existing "cannot score" branch: no payload, and it sorts to the end of the reranked block in RRF order (v3, V2-1). A refused candidate **with** text is sent text-only. The new path never sends an empty-text document. Tests T6/T7. | §1.3, §1.5 |
| **R-6** refusal evidence, the P2 rule, keying | The lab worker sends fork logs to `/dev/null` (QUERY.md "Process"), so the run evidence is a durable per-case JSON, `<p4 phase dir>/<case>/fq19_transform.json`, written by the model server's P4 replay transform and read by `fq19_row()` in `compare`. The lab's refused set comes from the lab's own `/score` body (T4M/M). One P2 exemption rule, judged on R alone. The transform keys on the **transformed** body and stores the untouched body, key and removed indices in T4H. | §1.4, §5.3 |
| **R-7** F-Q-20 evaluation not exact | An explicit content-equality check comes first. The seed-pinned recomputation is the **only** way a highlight difference passes; the fallback rules are diagnostic annotations. Reclassification of the gate (d) row is defined (`fq20_row`). A test shows an unexplained difference still fails. | §2.3, §5.4 |
| **R-8** goldens | The F-Q-20 commit flips the highlight cases to `exact: true`, removes `HIGHLIGHT_NOTE` where it no longer applies, and regenerates `test_retrieval_goldens` and `testdata/q1_retrieval_goldens.json` with their generators. The F-Q-21 commit regenerates the S2/S14 bodies in them. Both tests are added to §6.2. | §2.2, §3.2, §6.2 |
| **R-9** E-M1 survives | E8 added: a sparse-only `TEXT_LEXICAL` search on a text index (no dense). It kills E-M1. | §3.4 |
| **R-10** oracle tree | The oracle is the **current** `vision_sidecar/` with exactly the five lab-changed vendored files replaced by the git blobs whose sha256 equals `fork_sha256`, and those five manifest entries restored to the fork digests. The test is "differs in exactly those five files plus `manifest.json`". | §4.3 |
| **R-11** 23 cases, not 25 | Added `tcm-q4-r1` and `mus-q5-r1`, both rerank-on and both present in `cases.json`. In `r20261013t200939` their P1 answers carried 15 of 50 and 5 of 8 empty-content chunks, hydrated through vision. That shows directly that S21 hydration still returns those chunks with the clause in place. The block now has 25 cases. | §6.1 |
| **R-12.1** text-only scroll wording | It now reads "unreachable on the Qdrant path from `Dealer.search` (search.py:1496-1500)". | §3.2 |
| **R-12.2** S16 trigger | Documented in §3.6 Risks and handled by R-2. | §3.3, §3.6 |
| **R-12.3** golden from `lookup` | The golden is generated from `wordnet.synsets(tk)` order directly, independently of `Dealer.lookup`. | §2.2, §2.4 |
| **R-12.4** seed verification | `isolate()` clears `os.environ` (canonical_bootstrap.py:217). The harness ready frame therefore records `hash("q1e-seed-probe")`, and the recomputation child must reproduce it under the recorded seed. | §2.3, §5.4 |
| **R-12.5** silent degradations | Listed as register candidates: the `_encode_image_for_jina` silent `None` (rerank_model.py:541-542), and `id2image` failures logged at DEBUG (search.py:2080-2085). | §7 |
| **R-12.6** line references | Payload append at search.py:2090; `tokenize_table` list branch 1181-1196. | §1.3, §3.5 |

### Re-measured counts (2026-10-14, read-only, both stores, Qdrant 1.19.0)

| measure | lab `qdrant-go` | production `qdrant` |
|---|---|---|
| text-collection points | 375,306 | 541,890 |
| `content_with_weight == ""` (v1 clause) | 5,008 | 5,423 |
| v2 nested predicate (empty content, `question_kwd` empty, `artifact_label` empty or `""`) | **5,008** | **5,423** |
| points whose exact embedding text is `"None"` (full scan through the vendored `chunk_embedding_text`) | 5,009 | 5,424 |
| … of which matched by the v2 predicate | 5,008 | 5,423 |
| … not matched: markup-only content | 1 (point `330c12bd-3870-5bf2-bd61-415bb38584fb`, TCM document `4dcff8ae399ba379b45c4475b9fe09d8`, content `"\n</td>\n</tr></table>"`, no `img_id`) | 1 (the same point) |
| … not matched: whitespace-only content | 0 | 0 |
| … not matched: blank or markup-only questions | 0 (`question_kwd` is absent on every point) | 0 (absent on every point) |
| empty content that has questions or a label (excluded by v1, kept by v2) | 0 | 0 |
| `artifact_label` present (always non-empty) | 3,703 | 3,968 |
| per imported dataset matched by v2 (music / TCM / Psychology) | 722 / 4,083 / 203 | 722 / 4,083 / 203 |

- **Qdrant semantics on these fields:**
  - `is_empty(question_kwd)` = all points (the field is missing);
  - `is_empty(artifact_label)` = the points without a label (371,603 / 537,922);
  - `artifact_label match ""` = 0;
  - `is_empty(content_with_weight)` does not match `""` (0).
- The v2 predicate set is a subset of the v1 clause set with an equal count, so the sets are identical on today's
  data. v1's read-only gate (b) evidence (§3.1 table) carries over unchanged.

## 0. What the investigation changed in the report draft

| report claim | finding | evidence |
|---|---|---|
| F-Q-19: three degenerate images (1×213, 1×266, 23×411) | Only **two** violate the processor contract. 23×411 is accepted. The 400 names the first offender only. | processor probe (§1.1); ratios of all 36 images in the R request (§1.1) |
| F-Q-19 proposed rule "both sides at least 28 px and aspect ratio ≤ 200" | The only refusing constraint is `max(h,w)/min(h,w) > 200`. Sizes 1×1, 5×5, 14×14, 27×27 and 1×200 are accepted. A 28-px rule would drop valid images. | §1.1 |
| F-Q-20: "sort before truncating" | WordNet sense order is a meaningful, deterministic signal. A second nondeterminism feeds the same highlight output: `search.py:1470/1598` builds the highlight keyword list from a `set`, and `get_highlight` depends on keyword order. | §2.1 |
| F-Q-21: "one shared dense vector (the empty string's embedding)" | The vector is `0.1·emb(document name) + 0.9·emb("None")`, so it is **one vector per document**. | §3.1 |
| F-Q-21: "empty chunks should not be indexed" | They are vision hydration targets and must stay indexed. They must be excluded only from the competing similarity legs. | §3.1 |
| (harness) | The production harness runs the **live** `vision_sidecar/vendor/` tree. Fixing vendored files would fix the "production" side too, so a re-run needs an oracle tree (§4.3). | `q1e_driver.py:1720-1735` |

## 1. F-Q-19 — one processor-refused image fails the whole multimodal rerank

### 1.1 Facts

- **Runtime.** Container `jina-reranker-m0`, image `vllm/vllm-openai:v0.25.1`, `transformers 5.13.1`.
  - Serve command: `vllm serve jinaai/jina-reranker-m0 --revision 94bfe0aeb2d4dd7978362699cddd5893d4e0adc8
    --hf-config-path /jina-config … --max-num-seqs 2 --mm-processor-cache-gb 0`.
  - `/jina-config/config.json`: `"architectures": ["JinaVLForRanking"], "model_type": "qwen2_vl"`.
  - `preprocessor_config.json`: `Qwen2VLImageProcessor`, `min_pixels 3136`, `max_pixels 602112`, `patch_size 14`,
    `merge_size 2`.
- **The contract.**
  - vLLM `jina_vl.py` subclasses `Qwen2VLMultiModalProcessor`.
  - `qwen2_vl.py:43` imports `smart_resize` from `transformers.models.qwen2_vl.image_processing_qwen2_vl`.
  - That function raises exactly one error: `max(height, width) / min(height, width) > 200` ("absolute aspect ratio
    must be smaller than 200"). Every other size is resized.
  - The PIL variant has the same bound.
- **Probe** (offline, in the container, `AutoImageProcessor` at that revision; sizes are width × height):
  - accepted: 23×411, 1×200, 2×400, 27×27, 1×1, 5×5, 10×1990, 14×14, 28×5600, 1×150, 3×500;
  - refused: 1×213, 1×266, 2×401 (200.5), 28×5601 (200.04);
  - the bound is strict.
- **The failing request** (`RMTX/psy-q7-r1`, 400): 100 documents, 36 with an image.
  - Over the bound: candidate 12 (1×213) and candidate 13 (1×266).
  - Next largest: candidate 17 (23×411, ratio 17.9).
  - Both refused candidates have OCR text (`rerank_400_degenerate_images.json`).
- **The whole matrix:** 34 `/score` requests, 1,809 images. Only those two exceed the bound.
- **Code:**
  - `rerank_model.py:342-395` puts every image into one `/score` body;
  - `search.py:2096-2115` falls back to RRF order for the whole query;
  - production is byte-identical;
  - candidate images are PIL images from `id2image`.

### 1.2 Alternatives weighed

| option | outcome | verdict |
|---|---|---|
| **A. Check each image against the processor contract before sending** | One request, deterministic. The limit is the model processor's documented bound, named as such. | **Recommended** |
| B. On a 400, retry without images | Double latency. One bad crop strips every image. It reacts to any 400, so it hides causes. | Rejected |
| C. On a 400, bisect | ≈7 extra calls of up to ~20 s each, 400-body parsing, nondeterministic under transient errors. | Rejected |

Any remaining 400 keeps the existing raise and the loud RRF fallback.

### 1.3 Change (lab; vendored files, L1-recorded per §4.1)

**`vision_sidecar/vendor/rag/llm/rerank_model.py`**
1. `QWEN2_VL_SMART_RESIZE_MAX_ASPECT_RATIO = 200`. Its comment cites `transformers …image_processing_qwen2_vl.smart_resize`,
   as used by vLLM's Qwen2-VL processor for jina-reranker-m0, and the verified versions (transformers 5.13.1, vLLM
   0.25.1, model revision `94bfe0ae…`).
2. `JinaRerank.image_refusal(image) -> str | None`:
   - returns a reason only when the instance takes the vLLM `/score` path
     (`supports_multimodal()` and `_looks_like_local_vllm_score_endpoint(self.base_url)`);
     - and `image.size` gives `max(w, h) / min(w, h) > 200`;
     - or a side is 0 (division guard; not observed).
   - Otherwise it returns `None`. The hosted `/v1/rerank` path always gets `None`: Jina's hosted preprocessing is not
     observable, and neither the lab nor production uses it (stated limit).
   - Only PIL images reach this path today. A non-PIL input is not measured and returns `None`; the docstring says
     so.
3. `_score_multimodal_vllm` is unchanged apart from a docstring note that refused images never reach it from
   `search.py`. The `/score` raise path is unchanged.

**`vision_sidecar/vendor/api/db/services/llm_service.py`**
4. `LLMBundle.image_refusal(image)` delegates to `getattr(self.mdl, "image_refusal", None)`. It returns `None` when
   the model has no such method, the same pattern as `supports_multimodal`.

**`vision_sidecar/vendor/rag/nlp/search.py`** (`_rerank_candidates_post_fusion`, multimodal branch, 2066-2091)
5. After `image_obj` is loaded and before the payload append (2090), when `image_obj is not None`, call
   `refusal = rerank_mdl.image_refusal(image_obj)` (an exception is treated as `None`). If it returns a reason:
   - log one WARNING: `"Post-fusion rerank: image %s of candidate %d refused by the Qwen2-VL smart_resize contract
     (%s)"` with the image id, and count it in `images_refused`;
   - close the image, and set `image_obj = None`;
   - **text present:** the payload is text-only (`{"text": text, "image": None}`), so the candidate keeps its slot
     and is scored on its OCR;
   - **text empty:** take the existing "cannot score" branch (`continue`). The candidate gets no payload and sorts to the end of the reranked block in RRF order, ahead of `rrf_tail`
     (the same as today's no-text/no-image candidate; v3 V2-1), with
     no payload, and is counted as `refused_unscored`. **The refusal path never sends an empty-text document.**
6. Add `images_refused=%d refused_unscored=%d` to the existing INFO summary line.

### 1.4 Parity consequence and how it is evaluated

- **Scope:** only `/score` requests containing an image over the bound. In this matrix: `psy-q7-r1` alone.
- **Why not M against R.** F-Q-21 changes the lab's text candidates in P1 but not production's in P2.
  - Measured: `psy-q7-r1`'s fused text answer keeps its top-100 set but swaps one id in its top 50.
  - So the evaluation happens **inside P4**, where both sides get the same Qdrant answers.
- **Lab logs are not evidence in the run.** The query worker sends fork logs to `/dev/null` (`QUERY.md` "Process",
  line 21; the Go `stderrGrammar` admits only ready and exit lines). The WARNING and the counts are pinned by unit
  tests (§1.5). They are visible wherever fork logs are kept, but not in the lab run.
- **P4 replay transform** (`q1e_model_server.py`, replay mode, production P4 side only). For each production
  `/score` request:
  1. decode every image part's base64, and remove the parts whose PIL size gives `max/min > 200`;
  2. **key = `canonical_body` of the transformed request**. This is the reverse of R9, which keys the untouched body.
     It must be so here, because the transformed body is what matches the lab's M entry;
  3. write the T4H entry with the untouched body, the untouched key, the transformed key, the removed indices and
     sizes, and `hit`;
  4. write the durable per-case artifact `<p4 phase dir>/<case>/fq19_transform.json`:
     `{"untouched_key", "transformed_key", "removed": [{"index", "width", "height", "ratio"}], "hit": bool,
     "bound": 200}`.
- **Row `F-Q-19 image refusal`**, computed by `fq19_row(case)` in `compare` from `fq19_transform.json`, the T4M/M lab
  `/score` body and the gate (d) / rerank-transcript rows. It passes when:
  1. `removed` is non-empty and `hit` is true. The transformed production request equals a lab M request, which is
     2xx with one finite score per document;
  2. S_lab, the indices where the untouched production body has an image part and the lab body has none, equals the
     set of `removed` indices. Every one has ratio > 200;
  3. gate (d) and the rerank transcript are equal for the case.
  - A case with `removed` empty is not an F-Q-19 case, and nothing changes for it.
  - A transformed request that misses fails the row.
- **P2 exemption, the one rule**, judged on R alone. A `/score` 400 is exempt only when:
  - its body contains `Failed to apply Qwen2VLProcessor`; and
  - R's own request contains at least one image part with a decoded ratio > 200.
  - Every other non-2xx is a phase failure. (§5.1 now cites this rule, not the row.)

### 1.5 Tests and mutants

- **Pins** (`vision_sidecar/test_prodbug_rerank_refusal.py`, lab runtime; stub models, PIL synthetic images, no
  network):
  - T1: in search, a 1×213 and a 213×1 image candidate with text are sent text-only. Each keeps its slot, and the
    scores map back to the original positions.
  - T2: `image_refusal` returns `None` for 1×200, 23×411, 1×1 and 28×5600, and a reason for 1×201.
  - T3: each refusal logs one WARNING naming the image id and ratio. The INFO line carries
    `images_refused`/`refused_unscored`.
  - T4: a model that raises still falls back to RRF with the WARNING.
  - T5: a stub `/score` 400 still raises (no retry).
  - T6: a refused candidate **without** text gets no payload and sorts to the end of the reranked block in RRF order (before `rrf_tail`). No document with
    `text == ""` reaches `score_multimodal` (the stub asserts it).
  - T7: the payload of a refused candidate carries `image: None`, and the image is closed.
  - T8: `image_refusal` on the hosted (non-vLLM) Jina path and on `LLMBundle` without the method returns `None`.
- **Mutants:**

  | id | mutation | killed by |
  |---|---|---|
  | R1 | `>` → `>=` | T2 |
  | R2 | 200 → 300 | T1, T2 |
  | R3 | `h / w` instead of `max/min` | T1 (213×1) |
  | R4 | refused candidate with text: payload dropped | T1 |
  | R5 | refused candidate without text: payload `{"text": ""}` sent | T6 |
  | R6 | per-image WARNING removed | T3 |
  | R7 | counts omitted from the summary | T3 |
  | R8 | retry-without-images added | T5 |
  | R9 | `image_refusal` applied on the hosted path | T8 |
  | R10 | the refused image is still passed in the payload | T7 |

### 1.6 Register entry

> ### PB-1 (F-Q-19): one processor-refused image fails the whole multimodal rerank
> - **Where:** `rag/llm/rerank_model.py` `JinaRerank._score_multimodal_vllm` (342-395; vendored at the same path).
>   Fallback in `rag/nlp/search.py` `_rerank_candidates_post_fusion` (2096-2115).
> - **Bug:** every candidate's image goes into one vLLM `/score` request to jina-reranker-m0. vLLM's Qwen2-VL processor
>   refuses any image with `max(h,w)/min(h,w) > 200` (transformers `smart_resize`). One such image (e.g. a 1×213 px
>   crop) makes the request 400 "Failed to apply Qwen2VLProcessor", and the whole query falls back to RRF order.
> - **Evidence:** run `r20261013t200939`, `psy-q7-r1`: lab and production both 400, candidates 12 (1×213) and 13
>   (1×266) of document `a6b6a296…`. `rerank_400_degenerate_images.json`. Processor probe on transformers 5.13.1 /
>   vLLM 0.25.1.
> - **Lab fix:** `<commit>`. `search.py` asks the model's `image_refusal` (the bound named after `smart_resize`).
>   Refused images are dropped from the payload and logged and counted. A candidate with OCR text is scored
>   text-only; one without text is left unscored at the end of the reranked block. Pins `test_prodbug_rerank_refusal.py`; mutants
>   R1-R10. Vendored records: `rerank_model.py`, `llm_service.py`, `search.py`.
> - **Comparison:** asserted deviation `F-Q-19 image refusal`, evaluated in P4 through the model server's transform
>   (`fq19_transform.json`). P2's 400 is exempt on R alone.
> - **Production status:** open.

### 1.7 Risks

- **The bound is a property of the server's processor version.** Mitigation:
  - the cited constant;
  - the live probe (§6.2 step 7);
  - any new constraint still surfaces as the loud 400 → RRF fallback.
- `search.py` now consults the reranker for its processor contract. The coupling is explicit, through one model
  method that returns `None` for every other reranker.

## 2. F-Q-20 — synonym expansion and highlight keywords are nondeterministic per process

### 2.1 Facts

- **Synonyms.** `synonym.py:79-101` `Dealer.lookup`:
  - the WordNet fallback builds a **set** of synset head words, discards `tk`, and returns `list(...)[:topn]`;
  - set order follows the `PYTHONHASHSEED`-randomised string hash;
  - byte-identical to production.
- **Callers:**
  - `rag/nlp/query.py:76, 113, 135, 222`;
  - `memory/services/query.py:71, 111, 133` (not retrieval).
- **Effect on the Qdrant path: highlights only.**
  - `qdrant_conn._text_score` / `_query_terms` (370-410) use `original_query` and the alias groups.
  - `retrieval()` takes the backend `_score` (2518-2523), so `rerank()` / `rerank_with_knn()` do not run.
  - In this matrix: the six `-hl` cases.
- **Second nondeterminism.** `search.py:1470` `kwds = set([])` … 1598 `keywords = list(kwds)` feeds `get_highlight`
  (1799-1824), which applies one `re.sub` per keyword in list order. Demonstrated: `["herb tea","tea"]` →
  `<em>herb tea</em>`; `["tea","herb tea"]` → `herb <em>tea</em>`.
- **Synset order** (lab runtime):
  - `give`: `yield, hold, render, impart, establish, sacrifice, pass, grant | …`;
  - WordNet numbers senses by tagged frequency, and NLTK `synsets()` keeps index order;
  - `establish` stays 5th for `give`.
- **Go.** `internal/service/nlp/synonym.go:154-211` dedups the same head words and then `sort.Strings`.
  - `wordnet.go:556-` `Synsets` mirrors NLTK's traversal.
  - Callers are upstream Go retrieval only (`query_builder.go:325, 424, 478`). Fork datasets never use them.

### 2.2 Change (lab; vendored files, L1-recorded)

1. **`synonym.py` step 2:**
   - `heads = dict.fromkeys(re.sub("_", " ", syn.name().split(".")[0]) for syn in wordnet.synsets(tk))`;
   - `heads.pop(tk, None)`; `return [t for t in heads if t][:topn]`;
   - a comment states that this is the deterministic, frequency-led WordNet sense order.
2. **`search.py`:**
   - 1470 `kwds = {}`; 1588/1594 `kwds.setdefault(...)` (it keeps the first insertion position and never
     reorders); 1598 `keywords = list(kwds)`;
   - the `kk in kwds` test stays.
3. **Goldens (R-8).** In the same commit:
   - in `harness/gen_retrieval_goldens.py`, set the highlight cases (`HIGHLIGHT_NOTE`, e.g. 1320-1321) to
     `exact: true` and remove `HIGHLIGHT_NOTE` where it no longer applies. F-Q-10's `exact: false` (tenant order)
     stays;
   - regenerate `test_retrieval_goldens`' committed golden with the generator, so `NOT_EXACT` shrinks accordingly;
   - regenerate `vision_sidecar/testdata/q1_retrieval_goldens.json` (used by `test_canonical_query.py` through
     `q1_fake_gateway.py`) with its generator;
   - never hand-edit the goldens. If a highlight case still moves across seeds after the fix, stop and investigate:
     do not keep it `exact: false`.
4. **Go alignment (separable).**
   - The shared golden `internal/service/nlp/testdata/synonym_order_golden.json` is generated **from
     `wordnet.synsets(tk)` order directly**: first-occurrence head words minus the token, top 8. The generator does
     not call `Dealer.lookup` (R-12.3). The token list is fixed and neutral; it includes tokens with more than 8
     heads, e.g. `give`, `run`, `set`.
   - Pinned by a Python test and a Go test.
   - If the Go test shows `Synsets` matches NLTK's order, replace `sort.Strings(wnRes)` with first-occurrence order.
     Otherwise stop and report.

### 2.3 Parity consequence and how it is evaluated (exact; R-7)

- After the fix the lab is deterministic, while production stays hash-ordered per process. Any `-hl` case may now
  differ.
- **Seed pin.**
  - The production harness container is started with an explicit, recorded `PYTHONHASHSEED` (`docker run -e`; it is
    read at interpreter start, before `isolate()` clears the environment).
  - The harness ready frame records `seed_probe = hash("q1e-seed-probe")`, because the environment cannot echo the
    seed after `isolate()`.
  - The production harness is one long-lived process (lab image, `/lab-python` 3.13). Its only `os.fork()` is the
    `--probe-sockets` negative probe.
- **`fq20_row(case)`** in `compare`, for each gate (d) row of a `-hl` case:
  1. **Preconditions.** Every gate (d) diff is a `chunks[i].highlight` field. Any other gated field fails the row.
  2. **Content equality.** For each differing chunk i, the lab and production recorded responses
     (`p4_*/{lab,prod}/<case>/response.json`) have equal `content_with_weight` and equal chunk id. Otherwise fail.
  3. **Recomputation**, in the same lab image and interpreter, with the lab NLTK data:
     - a child interpreter under the recorded seed must first reproduce `seed_probe`, or the row fails;
     - the lab keyword list comes from the fixed tree; production's comes from the oracle tree (§4.3) under the
       recorded seed;
     - `get_highlight(content, keywords)` is computed for both sides.
  4. **Pass only** when every differing chunk's recorded lab highlight equals the lab recomputation **and** the
     recorded production highlight equals the production recomputation. The gate (d) row is then reclassified
     `asserted_deviation` with `"deviation": "F-Q-20"` and a reference to the `fq20` record, the same mechanism F-Q-16
     uses.
  5. Anything else fails the row: an unreproduced highlight, a seed-probe mismatch, a content difference.
- **Diagnostics only:** the v1 rules (i) a synonym truncated by the top-8 limit and (ii) keyword nesting are written
  into the row as annotations. They never pass it.

### 2.4 Tests and mutants

- **Pins** (`vision_sidecar/test_prodbug_synonym_order.py`, lab runtime):
  - S1: `lookup("give")` under `PYTHONHASHSEED` 1 and 2 (child interpreters) equals the golden;
  - S2: every golden token. The golden comes from `wordnet.synsets` order, independently of `lookup`;
  - S3: the token itself is never returned; dictionary hits keep file order and `topn`;
  - S4: the highlight keyword list is equal across two seeds and in `question()` order;
  - S5: the `herb tea` / `tea` marking;
  - Go: `TestSynonymLookupMatchesSharedGolden`.
- **Harness pins** (`test_q1e3.py`):
  - F20-1: a planted highlight difference that the recomputation reproduces is reclassified;
  - F20-2: an **unexplained** highlight difference fails (the regression scenario: an `<em>` term both keyword lists
    contain is dropped);
  - F20-3: a content difference fails;
  - F20-4: a seed-probe mismatch fails;
  - F20-5: a non-highlight diff fails;
  - F20-6: the diagnostic rules alone never pass.
- **Mutants:**
  - Z1: the set comprehension (S1);
  - Z2: `sorted` (S1, S2);
  - Z3: no `pop(tk)` (S3);
  - Z4: `[:topn+1]` (S2);
  - Z5: `kwds = set()` (S4);
  - Z6: Go `sort.Strings` (Go golden);
  - Z7: `fq20_row` skips the content check (F20-3);
  - Z8: `fq20_row` passes on a diagnostic rule (F20-2, F20-6);
  - Z9: the seed-probe check skipped (F20-4).

### 2.5 Register entry

> ### PB-2 (F-Q-20): synonym expansion and highlight keywords depend on the process hash seed
> - **Where:** `rag/nlp/synonym.py` `Dealer.lookup` (79-101) and `rag/nlp/search.py` `Dealer.search` (1470,
>   1586-1598); vendored at the same paths.
> - **Bug:** WordNet synonyms are collected in a `set` and cut with `list(set)[:8]`. The highlight keywords are also a
>   `set`. Which synonyms survive and the order `get_highlight` marks them in change between processes. Example:
>   "give a TCM HERBAL treatment for sinusitis" marks `establish` in one process and not in another. Overlapping
>   keywords are marked differently depending on order.
> - **Evidence:** run `r20261013t200939`, gate (d) `tcm-q1-hl`, `chunks[48].highlight` (chunk `e1fa3af322a4426b`). Top-8
>   lists differ under `PYTHONHASHSEED` 1/2/3. The retrieval goldens had to mark highlight cases `exact: false`.
> - **Lab fix:** `<commit>`. WordNet sense order (first occurrence) and an ordered keyword set. The highlight goldens
>   become exact. Pins `test_prodbug_synonym_order.py` and the shared golden; mutants Z1-Z9.
> - **Comparison:** asserted deviation `F-Q-20 synonym order` on gate (d) highlight fields, admitted only through the
>   seed-pinned recomputation.
> - **Production status:** open.

### 2.6 Risks

- On other engines (ES/Infinity) the synonym order also changes match text. Those engines are not used for fork
  datasets.
- An NLTK data upgrade fails the golden loudly; that is intended.
- The Go alignment changes upstream Go retrieval, so it is separable.

## 3. F-Q-21 — chunks whose embedding text is "None" compete in text similarity with one shared vector per document

### 3.1 Facts (read-only, Qdrant 1.19.0 both sides)

- **Tie members.** The 6 failing gate (b) rows' one-side-only ids (up to 200 per side per row): all have
  `content_with_weight == ""`.
  - Documents: TCM `40a0dbb2…` (tcm-q7), TCM `406660ae…` (tcm-q8), music `f24c97a3…` (mus-q1/q2-doc).
  - Payload: `doc_type_kwd "image"`, `docling_self_ref "#/pictures/N"`, `img_id` set, no label, no questions.
- **Counts:** see "Re-measured counts" above.
  - In matrix documents: `40a0dbb2…` 426 of 858 points, `406660ae…` 475, `f24c97a3…` 268, `a6b6a296…` 164.
  - Production has 415 more in datasets outside the import.
- **One vector per document.** 50 sampled empty points of `40a0dbb2…` hold 1 distinct vector; so do 50 of
  `f24c97a3…`.
- **The defect predicate.**
  - The fork embeds `chunk_embedding_text(question_kwd, content_with_weight, artifact_label)`:
    `common/string_utils.py:134-145`; legacy `task_executor.py:2119`; chunk routes `chunk_api.py:82-89, 1216, 1386`;
    sparse `sparse_vector.py:157`.
  - The refactored executor's `EmbeddingUtils.prepare_texts_for_embedding` (`embedding_utils.py:55-87, 211-242`) has
    the same rule: questions else content, label prefix, `strip_markup`, blank → `"None"`.
  - Blended `0.1·emb(docnm_kwd) + 0.9·emb("None")`, so one vector per document. The text is `"None"` exactly when:
    - the label is empty, **and**
    - `strip_markup("\n".join(question_kwd) or content).strip() == ""`.
- **Source.**
  - `docling_parser.py:1066-1081`: a caption-less picture → `[""]`.
  - `rag/nlp/__init__.py` `tokenize_table` list branch (1181-1196): `content_with_weight ""`, `doc_type_kwd image`.
- **Load-bearing.**
  - Vision region units reference these chunks: `task_executor.py:840-866`; lab check: chunk `6aebcf8c8036e2e0` is
    referenced by 1 `vision_region_chunk_id_kwd` and 2 `source_chunk_ids_kwd`.
  - S21 hydrates them by id.
  - In `r20261013t200939`, 61 of 82 cases' by-id hydration returned empty-content chunks. `tcm-q4-r1`'s P1 answer
    carries 15 such chunks of 50.
- **Fix shown read-only** on the 6 rows, with the clause, on both sides:

  | row | answer size | id sets | score sequences | ids differing only inside exact ties | largest tie |
  |---|---|---|---|---|---|
  | tcm-q7-r0/r1 | 1,024 | equal | equal | yes; the last score is unique | 2 |
  | tcm-q8-r0/r1 | 1,024 | equal | equal | yes | 2 |
  | mus-q1-doc-r0, mus-q2-doc-r0 | 755 | equal | equal | yes | 3 |

  The v2 predicate selects the identical set today, so this carries over.
- **Go path.** `internal/engine/qdrant/docengine.go:84` `InsertChunks` is unsupported, and `embedChunks` skips blank
  text (`tokenizer.go:470-475`). The only Qdrant indexer is the sidecar's fork code.

### 3.2 Design

**Query-time exclusion (covers existing and future data, every writer).**
- **Owner:** the vendored adapter `qdrant_conn.py`.
  - `search()` per-index loop, next to the `vision_context_only_b` precedent (1383-1386).
  - Gating: only for a non-vision, non-metadata index, and only when `dense_expr is not None or sparse_expr is not
    None`.
- **Condition key.** `search()` sets `condition = {**condition, "exclude_unembedded_text": True}`. Two places
  implement it:
  - **`_build_filter`** appends to `must_not` the nested filter
    `Filter(must=[FieldCondition("content_with_weight", MatchValue("")), IsEmptyCondition("question_kwd"),
    Filter(should=[IsEmptyCondition("artifact_label"), FieldCondition("artifact_label", MatchValue(""))])])`.
    - Serialized: `{"must":[{"key":"content_with_weight","match":{"value":""}},{"is_empty":{"key":"question_kwd"}},
      {"should":[{"is_empty":{"key":"artifact_label"}},{"key":"artifact_label","match":{"value":""}}]}]}`.
    - The exact bytes the lab's qdrant-client emits are captured once from a real lab request into a fixture. The
      gateway, the normaliser and the tests all use that fixture.
  - **`_matches_condition`** (in-memory, mirrors `is_empty`'s missing/null/`[]`) rejects a payload when all hold:
    - `content_with_weight == ""`;
    - `question_kwd in (None, [])` or the key is absent;
    - `artifact_label in (None, "")` or the key is absent.
- **Applies to:**
  - the hybrid prefetches (`_query_points_hybrid` 601-639);
  - `_search_points` (S14, 580-595);
  - the sparse-only text branch (`_query_points_sparse`, 641-659). That branch is not admitted by the gateway today,
    but the adapter covers it (E8).
- **Not applied to:**
  - scrolls without a similarity expression (S16 body, S17/S18/S21/S24/S25);
  - the text-only scroll branch, which is **unreachable on the Qdrant path from `Dealer.search`**
    (search.py:1496-1500). Its `_text_score` can score above 0 through title fields, so it is not "self-excluding";
  - vision collections;
  - the metadata index.
- **Stated limits (R-3).** A Qdrant payload condition cannot evaluate `strip_markup`, `strip()` or question blankness.
  These rows also embed as `"None"` but are **not** excluded:
  - markup-only content (1 point today, the same one on both sides; its document has no other such row, so it forms
    no tie block);
  - whitespace-only content (0);
  - non-empty but blank or markup-only `question_kwd` (0; the field is absent everywhere).
  - The data gate below records them on both sides. Covering them would need a derived payload field, which means
    writing the imported data. That is refused by the data constraint.

**Go gateway admission (exactly the nested clause).**
- `internal/forkquery/shapes.go`:
  - `leafSpec.unembeddedText bool`, set only on `textSearchLeaf` (`checkHybrid` 566-573, `checkDenseOnly` 576-597);
  - `checkMustNot` counts it and accepts exactly one clause that is `reflect.DeepEqual` to the parsed fixture
    (strict nested objects; no extra keys, no other values);
  - every other leaf refuses it.
- Update and regenerate (never hand-edit):
  - `vision_sidecar/QUERY.md`;
  - the Q1-a inventory (`docs/develop/audits/go_query_seam_20261008/q1a/inventory.md`, `fixtures/`), as a dated
    amendment;
  - `internal/forkquery` fixtures and goldens;
  - the S2/S14 bodies in `test_retrieval_goldens`' golden and `testdata/q1_retrieval_goldens.json`.

**Ingestion side (R-4: surface, never rewrite, never refuse).**
- **Go path: no change** (§3.1).
- **Sidecar (vendored `qdrant_conn.py`):**
  - `insert()` (1543-) counts the rows it writes to a text collection in each of three classes: predicate-matched
    (`""`, no questions, no label), whitespace-only, markup-only. It logs one INFO line per call with the counts.
    Content bytes stay exactly as the canonical chunk has them (`CANONICAL.md:25`).
  - `update()` (1586-1705): when the new payload sets `content_with_weight`, `question_kwd` or `artifact_label`, it
    counts and logs in the same way.
  - The case is reachable through `update()`: the chunk edit route re-embeds through `_chunk_embedding_text`
    (`chunk_api.py:1386-1390`), so an edit can create or clear a `"None"` row. The query predicate follows
    payload state at query time. So it is right after any edit in its own terms: adding questions to an empty chunk
    makes it non-matching and searchable.
  - The index worker's fork logs may not be retained in the lab, so the counts are not run evidence. The data gate
    is the durable backstop for every writer.
- **Go index gateway** (`internal/ingestion/forkindex/gateway.go` `checkUpsert`, 714-742): counts the canonical text
  points with whitespace-only or empty `content_with_weight` per attempt, and logs them (`common.Info`, attempt id,
  counts). It never refuses: the parser's output is legitimate.
- **Not done:**
  - skipping vectors at ingestion, which would be a second mechanism;
  - inventing caption text at the parser.

### 3.3 Parity consequence and how it is evaluated

- **The normaliser (R-1), `fq21_normalise(entries, side)` in `q1e_driver.py`**, the one helper used everywhere.
  - **Scope:** POST `/collections/<text collection>/points/query` entries.
  - **For each dense or sparse leaf** (each hybrid prefetch node, or the S14 top level), the leaf's
    `filter.must_not` must contain exactly one element that is JSON-equal to the fixture clause. Then:
    - remove exactly that clause's serialized bytes, plus one adjacent `,`, from the raw `request` within that leaf's
      `must_not` span;
    - check structurally that the stripped body, parsed, equals the original parsed body with that one element
      removed from each leaf.
  - **Outcomes, recorded per case** (`stripped`, `missing`, `unexpected`):
    - zero clauses in a leaf: left untouched, recorded `missing`; the body then differs and gate (a) fails it;
    - two or more clauses, a clause that differs from the fixture in any byte, a clause outside a leaf, or any clause
      on the production side or in a non-text or non-query body: left untouched, recorded `unexpected`. The row
      fails;
    - a failed structural check: recorded `unexpected`.
  - **Used:**
    - on the lab entries before **both** gate (a) calls: `gate_a_qdrant(L, P)` in P2 and `gate_a_qdrant(T4L, T4P)`
      in P4. So `qdrant_bodies` and `input_attribution`'s `inputs()` multisets see normalised requests;
    - in `derive-lf`, to compute production's key.
- **Gate (a) in P2 (R-2).** Normalise first, then run the existing attribution unchanged.
  - Effects of different text answers become `downstream`: neighbour, group and S25 bodies, and fused-hit order. The
    existing major-12 rule then requires `a_qdrant_p4 = passed`.
  - **New attribution `downstream_fq21_s16`** for an unpaired **lab-only** body. All of these must hold, judged from
    the L and P stores:
    1. the body is a POST `…/<text collection>/points/scroll` of the S16 shape (the document-scroll filter: kb_id +
       doc_id, no similarity);
    2. the nearest preceding lab text similarity query (normalised) answered **0** points;
    3. the production query paired with it (same normalised body, n-th with n-th) answered ≥1 points, and every
       answered point matches the F-Q-21 predicate on its recorded payload. The fork's hybrid and dense queries
       request `with_payload: true`, so the payload is in P.
  - Any other unpaired body still fails, including a production-only S16.
  - **V3:** `v3_explained` labels a count flag `fq21_s16` when its call matches a pair attributed
    `downstream_fq21_s16`. The label takes precedence over `body_difference`.
- **Row `F-Q-21 unembedded-text clause`** (`deviations.json`), per case:
  - `stripped` ≥ 1 on every lab text similarity body;
  - `missing` = `unexpected` = 0;
  - no clause on production.
- **P3, gate (b):** P3 sends the lab's stage bodies (with the clause) to both Qdrants, so equality is expected and the
  6 rows are predicted to pass.
- **P4.**
  - `derive-lf` adds, for every L text entry with stripped clauses, one F entry keyed by `canonical_body` of the
    normalised body, answering L's response. Each derived entry records its source key.
  - Production's S16, when the lab's did fire, is a plain scroll and is copied as today.
  - With both sides normalised, `a_qdrant_p4` compares equal bodies on equal inputs. It, gate (d) and the F-Q-16
    `lf_gate` (3343-3348) are expected to pass.
- **Data gates** (`q1e_data_gates.py`). All are read-only.
  - **Per phase snapshot:** per imported dataset and side, the count of points matching the predicate. Today 722 /
    4,083 / 203 on both sides. It is compared before and after each phase like the universe counts.
  - **Once per run** (the `data-gates` command; a full kb-scoped scroll, minutes per side): per imported dataset and
    side, the counts of
    1. exact-`"None"` rows not matched by the predicate (markup-only: TCM 1 on both sides, the same id; others 0);
    2. whitespace-only content (0);
    3. empty content with questions or a label (0).
    - Both sides must be equal; any new id fails the gate for review.
  - The universe `reachable` filter is unchanged (a superset).

### 3.4 Tests and mutants

- **Python pins** (`vision_sidecar/test_prodbug_empty_content.py`, lab runtime, fake client):
  - E1: hybrid on a text index: both prefetch filters carry the nested clause (equal to the fixture), and keep
    `available_int`;
  - E2: dense-only (`_search_points`): carries it;
  - E3: vision index: no clause;
  - E4: scroll, by-id, S16 retry (no similarity): no clause;
  - E5: metadata index: no clause;
  - E6: `_matches_condition` drops a `""` point with no questions or label. It keeps a `""` point with
    `question_kwd ["q"]` and a `""` point with `artifact_label "Figure 1"` (the R-3 chunk-edit scenario);
  - E7: `insert()` and `update()` leave content bytes unchanged (`"  \n"` stays) and log the three class counts;
  - E8: a sparse-only search (`MatchSparseExpr` on `TEXT_LEXICAL`, no dense) on a text index carries the clause
    (R-9).
- **Go pins.**
  - forkquery:
    - G1: the nested clause is admitted on hybrid and S14;
    - G2: without it, refused;
    - G3: the v1 flat clause, a nested clause missing the `question_kwd` or `artifact_label` part, or carrying an
      extra key or value, refused;
    - G4: the clause on vision, hydration, document-scroll or group filters, refused;
    - G5: duplicated, refused.
  - forkindex: G6: whitespace-only and empty content are admitted and counted, never refused.
- **Harness pins** (`test_q1e3.py`):
  - N1: P4 bodies with the clause pass `a_qdrant_p4` after normalisation;
  - N2: one more differing byte still fails;
  - N3: a second clause in a leaf is not stripped (`unexpected`), and the row fails;
  - N4: a different clause (the flat v1 clause, or a changed value) is not stripped;
  - N5: a clause on the production side, or on a scroll or vision body, is `unexpected`;
  - N6: `inputs()` equality holds after normalisation (equal inputs → equal bodies required);
  - N7: an unpaired lab-only S16 is attributed `downstream_fq21_s16` only when conditions 1-3 hold. It fails when the
    production answer has a non-predicate point, when the lab answer is not empty, and when it is production-only;
  - N8: the V3 label is `fq21_s16`;
  - N9: the derived F key equals production's `canonical_body`;
  - N10: the stripped count is in the row.
- **Integration (real Qdrant, read-only; the integration tier or the data gate):**
  - I1: the predicate's filtered count equals the full-scan classification on each side;
  - I2: a hybrid query with the clause returns no predicate-matching point.
- **Mutants:**

  | id | mutation | killed by |
  |---|---|---|
  | E-M1 | clause injected only when `dense_expr` is set | E8 |
  | E-M2 | the similarity guard removed (scrolls get it) | E4 |
  | E-M3 | `not _is_vision_index` dropped | E3 |
  | E-M4 | the `question_kwd` part dropped from the nested filter | E1, E6 |
  | E-M5 | the `artifact_label` `should` reduced to `is_empty` only | E6 (label `""`) |
  | E-M6 | Go `textSearchLeaf.unembeddedText` false | G1 |
  | E-M7 | Go accepts the flat v1 clause | G3 |
  | E-M8 | Go `documentScrollLeaf` admits it | G4 |
  | E-M9 | Go `checkUpsert` refuses whitespace content | G6 |
  | E-M10 | normaliser strips every occurrence | N3 |
  | E-M11 | normaliser strips any `content_with_weight` clause | N4 |
  | E-M12 | normaliser applied only to P2 | N1 |
  | E-M13 | the S16 attribution skips the "every point matches the predicate" check | N7 |
  | E-M14 | `derive-lf` keys the un-normalised body | N9 |
  | E-M15 | `insert()` rewrites whitespace content | E7 |

### 3.5 Register entry

> ### PB-3 (F-Q-21): chunks whose embedding text is "None" compete in text similarity with one shared vector per document
> - **Where:** produced by `deepdoc/parser/docling_parser.py:1066-1081` (caption-less pictures) and
>   `rag/nlp/__init__.py` `tokenize_table` (list branch 1181-1196). Embedded through `common/string_utils.py`
>   `chunk_embedding_text` (and `EmbeddingUtils`): blank text → `"None"`. Retrieved by `rag/utils/qdrant_conn.py`
>   `search` (no exclusion). Vendored at the same paths.
> - **Bug:** a chunk with no questions, no label and blank content gets `0.1·emb(document name) + 0.9·emb("None")`,
>   identical for every such chunk of a document, so for any query they tie as one block. Tie groups of 160-328 took
>   up to 328 of 1,024 text_dense candidates (TCM `40a0dbb2…`, `406660ae…`; music `f24c97a3…`). Which members survive
>   the limit depends on segment layout. The chunks are needed as vision hydration targets, so they must stay indexed.
> - **Evidence:** run `r20261013t200939`, gate (b) tcm-q7-r0/r1, tcm-q8-r0/r1, mus-q1-doc-r0, mus-q2-doc-r0. Counts
>   2026-10-14: production 5,423 matching the predicate (5,424 embedding `"None"`, the extra one markup-only); lab
>   5,008 (5,009). Equal per imported dataset. With the exclusion, the six rows' answers are equal on both sides.
> - **Lab fix:** `<commit>`. `qdrant_conn.search` excludes the predicate (empty content, no questions, no label) from
>   text-collection similarity legs only. The Go query gateway admits exactly that nested clause. Ingestion counts
>   predicate, whitespace-only and markup-only rows without rewriting. Data gates record them. Markup-only,
>   whitespace-only and blank-question rows are a stated limit. Pins `test_prodbug_empty_content.py`, forkquery and
>   forkindex tests, `test_q1e3` N1-N10; mutants E-M1-E-M15. Vendored record: `qdrant_conn.py`.
> - **Comparison:** asserted deviation `F-Q-21 unembedded-text clause`, normalised on gate (a) (P2 and P4). P4 uses
>   the re-keyed F. Gate (b) is expected equal.
> - **Production status:** open. 415 such points are outside the lab import.

### 3.6 Risks

- **Latency.** The nested condition is checked per candidate in filtered HNSW. Compare the re-run's P1 request times
  (previous max 20.5 s) and the V3 timeout flags.
- **Semantics.** `match: {value: ""}` on a text-indexed field and `is_empty` on missing fields were verified on
  1.19.0. I1 detects a change on upgrade.
- **S16 trigger (R-12.2).** A document-restricted query whose only text candidates are predicate rows now returns
  `total == 0`. The zero-hit `doc_id` retry (search.py:1565-1571) then fires a document scroll. That scroll returns
  the document's rows in document order, predicate rows included. Behaviour therefore changes on such queries. It is
  attributed in gate (a) (`downstream_fq21_s16`) and visible in V3 (`fq21_s16`).
- **Recall.** A page whose only text rows are predicate rows is reachable only through vision. Those rows had no
  text anyway.
- **Stated limit** for markup-only, whitespace-only and blank-question rows (§3.2), gated.

## 4. Cross-cutting prerequisites

### 4.1 L1 provenance for the vendored changes

- These are the first lab changes to vendored files (operator ruling 2026-10-08, L1). The manifest has no lab-change
  record yet.
- **Five changed files:**
  - `rag/llm/rerank_model.py` (PB-1);
  - `api/db/services/llm_service.py` (PB-1);
  - `rag/nlp/search.py` (PB-1, PB-2);
  - `rag/nlp/synonym.py` (PB-2);
  - `rag/utils/qdrant_conn.py` (PB-3).
- **Each entry gets** the new `bytes`/`sha256` plus `"lab_change": {"fork_sha256", "reason", "register": [...],
  "plan": "q1e3_prodbug_fix_plan.md"}`.
- **`vendor_tool`:**
  - `verify` checks `sha256`;
  - `plan_update` refuses to re-vendor a path that has a `lab_change` without an explicit flag.
- **`test_vendor.py`** asserts that the `lab_change` set equals exactly these five, and that each `fork_sha256` is the
  previously recorded digest.
- Add a dated L1 note in `go_lab_rebase_prompt.md`.

### 4.2 Lab-runtime test and mutation runner

- `vision_sidecar/harness/q1e3_prodbug_mutation_check.py` reuses `q1e2_mutation_check`'s rules.
  - It runs the pins in the lab image (`/lab-python`, `--network none`, the lab NLTK data, the inert service config
    of `test_vendored_inv171.py`) on a read-only temporary copy.
  - Harness pins (`test_q1e3.py`) stay on the host runner (`q1e3_mutation_check.py`).
- Go mutants run on a temporary `git worktree` through `bash build.sh --test <pkg> -run <pin>`. `build.sh` forwards
  extra arguments to `go test`.

### 4.3 The production harness must keep running the unmodified fork (blocking for any re-run; R-10)

- **Why.** `q1e_driver.py:1720-1735` mounts the live `vision_sidecar/` at `/sidecar`, and its vendor `rag/prompts`
  and `conf`, for the production harness. After the fix, production's side would run the lab's fixes.
- **Oracle definition.**
  - Start from the **current** `vision_sidecar/` tree.
  - Replace exactly the five `lab_change` files with the git blobs (from this repository's history, never from
    ragflow_p1) whose sha256 equals each entry's `fork_sha256`.
  - Restore those five `manifest.json` entries to the fork digests (drop `lab_change`).
  - Everything else stays current, including `lab_imports.py`, `canonical_bootstrap.py`, the harness and the
    isolation. `activate()` verifies `vendor/` against the oracle's own manifest, so the oracle starts cleanly.
- **Materialised** under `.runtime/q1e/oracle/<tree digest>/`. Its digest is recorded in every production phase
  result and in the proof.
- **Tests:**
  - the oracle differs from the live tree in exactly the five vendored files plus `manifest.json`;
  - `lab_imports.activate()` succeeds on it;
  - a blob whose digest is not `fork_sha256` refuses;
  - `command()` mounts the oracle for `/sidecar`, `rag/prompts` and `conf`, never `SIDECAR_DIR`.
- **Mutants:**
  - O1: mount `SIDECAR_DIR`;
  - O2: skip the digest check;
  - O3: keep the current manifest in the oracle (activation must refuse; test).

## 5. Harness and criteria changes for the comparison

All lab harness code is pinned in `test_q1e3.py` and mutated in `q1e3_mutation_check.py`.

1. **Criteria amendment** before any re-run (`criteria --amends criteria_2.json --ruling <id>`). It registers the
   rows:
   - `F-Q-19 image refusal` (§1.4);
   - `F-Q-20 synonym order` (§2.3);
   - `F-Q-21 unembedded-text clause` (§3.3);
   - the P2 `/score` exemption, R-alone (§1.4);
   - the `downstream_fq21_s16` attribution and the `fq21_s16` V3 label (§3.3).
2. **`fq21_normalise`** and its use in both gate (a) calls, in `inputs()` and in `derive-lf` (§3.3; pins N1-N10).
3. **Model replay transform** (§1.4):
   - transformed-body keying;
   - the T4H audit fields;
   - `fq19_transform.json`, and `fq19_row()` reading it.
   - Tests:
     - an over-bound image is stripped, keyed on the transformed body and recorded;
     - an in-bound image is never stripped;
     - the lab side and the record modes never transform;
     - a transformed miss fails;
     - the artifact is written for every production P4 `/score`.
4. **Seed pin** (§2.3):
   - `docker run -e PYTHONHASHSEED=<recorded>` for the production harness;
   - `seed_probe` in the ready frame;
   - `fq20_row()` with the recomputation tool (lab image), pins F20-1..6.
5. **Data gates** (§3.3): the per-phase predicate counts, and the once-per-run unmatched / whitespace / text-input
   counts.
6. **Oracle tree** (§4.3).
7. **Proxies:** the Qdrant proxies are unchanged.

## 6. Re-run to show the fixes (planned; needs a lab window and production read-only access; not run)

### 6.1 Scope

- F-Q-21 touches every text body. A full 82-case matrix is recommended as the next acceptance run.
- One block (new run id, new labels), **25 cases**, all verified present in `q1e3/cases.json`:

  | purpose | cases |
  |---|---|
  | F-Q-19 | `psy-q7-r1`; `psy-q7-r0` (control) |
  | F-Q-19 no-op on rerank cases | `psy-q1-r1`, `mus-q1-r1`, `tcm-q1-r1`, `all-tcmq1-r1` (transform removes nothing) |
  | F-Q-20 | `psy-q1-hl`, `psy-q2-hl`, `mus-q1-hl`, `mus-q2-hl`, `tcm-q1-hl`, `tcm-q2-hl` |
  | F-Q-21 gate (b) | `tcm-q7-r0`, `tcm-q7-r1`, `tcm-q8-r0`, `tcm-q8-r1`, `mus-q1-doc-r0`, `mus-q2-doc-r0` |
  | F-Q-21 gate (a), P4, S16 | `psy-q1-r0`, `mus-q2-r0`, `tcm-q1-r0`, `all-psyq1-r0`, `tcm-q1-doc-r0` (with F-Q-16) |
  | F-Q-21 hydration kept; F-Q-19 on vision candidates | `tcm-q4-r1` (P1 answer in `r20261013t200939`: 15 of 50 chunks empty-content, hydrated), `mus-q5-r1` (5 of 8) |

- P1 is about 4 min (701 s per 82 cases). The other phases scale the same way.

### 6.2 Sequence

1. Implement and pin each fix (§1, §2, §3), each with its vendored record and register entry.
2. Green:
   - `bash build.sh --test ./internal/forkquery/... ./internal/ingestion/forkindex/... ./internal/service/nlp/...`;
   - the lab-runtime pins and `q1e3_prodbug_mutation_check.py`;
   - `test_vendor.py`;
   - `test_retrieval_goldens.py` and `test_canonical_query.py`, after regeneration (R-8);
   - `test_q1e3.py` and `q1e3_mutation_check.py`.
3. `codex-code-reviewer` review of the diff (and this amended plan before implementation).
4. Rebuild the lab app image and record its digest.
5. Criteria amendment (§5.1). Materialise and verify the oracle (§4.3); without it the run is invalid.
6. Phases:
   - `data-gates` (including the once-per-run scans), then `proof before`;
   - P1 (lab window);
   - P2 (production read-only, oracle tree, seed pinned);
   - P3;
   - `derive-lf`;
   - P4;
   - `compare`;
   - `proof after` = `before`.
   - Every production touch is read-only and under `timeout`.
7. **Live contract probe** in the window, through the model egress:
   - 1×201 → expect 400 "Failed to apply Qwen2VLProcessor";
   - 1×200 + 23×411 → expect 2xx.
   - No empty-text document is probed: the refusal path never sends one (T6). The pre-existing silent-encode path
     that can is a register candidate (§7).

### 6.3 Acceptance

- **F-Q-19:**
  - `psy-q7-r1`: P1 has no non-2xx;
  - `fq19_transform.json` has `removed` = {12, 13}, `hit` = true, and S_lab = {12, 13} (candidate 17 keeps its
    image);
  - gate (d) and the rerank transcript are equal;
  - the P2 400 is exempt by the R-alone rule;
  - `removed` is empty on every other case.
- **F-Q-20:** every `-hl` gate (d) row passes, or is reclassified through `fq20_row`. No highlight difference passes
  any other way.
- **F-Q-21:**
  - gate (b) passes on the six rows;
  - the F-Q-21 row has `missing = unexpected = 0`;
  - `a_qdrant_p4`, gate (d) and the F-Q-16 `lf_gate` pass;
  - P2 gate (a) is `passed` or `downstream`, with any S16 attributed `downstream_fq21_s16`;
  - the data gates are equal on both sides and unchanged across phases;
  - P1 times show no regression;
  - `tcm-q4-r1` / `mus-q5-r1` answers still carry hydrated empty-content chunks.
- **Overall:** no failure outside the registered rows; proof after = before.

## 7. Order, review and reporting

- One commit per fix (pins, mutants, vendored record, register entry, regenerated goldens). Then one commit for the
  harness and criteria. Then the re-run evidence after an operator-approved window.
- The amended plan and each diff go to `codex-code-reviewer` (gpt-6.1-sol). Every finding is verified against the
  code.
- **The main session updates `q1e_report.md`:**
  - F-Q-19: two refused images; the bound;
  - F-Q-20: the second set;
  - F-Q-21: the `"None"` vector, `406660ae…`, the counts, the hydration role, the predicate.
- **Findings outside this slice; register candidates for the operator:**
  1. `search.py:1685` `insert_citations` `list(set(...))[:4]`: citation choice depends on the hash seed (chat path).
  2. `rerank_model.py:541-542` `_encode_image_for_jina` returns `None` on any encode exception without logging. The
     candidate silently goes text-only, or becomes an empty-text `/score` document when it has no OCR text (R-12.5).
  3. `search.py:2080-2085`: an `id2image` failure is logged at DEBUG only. The candidate silently loses its image
     (R-12.5).
  4. The hosted Jina `/v1/rerank` multimodal branch: refusal behaviour unknown; unused.
  5. Text points with content but empty `content_ltks` (lab 18; production 37 plus 8 without the field). They have
     their own vectors and were not investigated.
