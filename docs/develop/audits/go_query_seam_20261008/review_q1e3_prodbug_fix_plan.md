# Review: q1e3_prodbug_fix_plan.md (Gate Q1-e3, F-Q-19/20/21 lab fixes)

- Reviewed: `docs/develop/audits/go_query_seam_20261008/q1e3_prodbug_fix_plan.md` (untracked), branch
  `spike/go-qdrant-rc1`, HEAD `ba036d966`.
- Reviewer: codex gpt-6.1-sol (profile: default) run in parallel with an in-model pass; every finding below was
  checked against the code by the in-model reviewer. Status VERIFIED = code read at the cited lines; SUSPECTED =
  not confirmed.
- Written incrementally.

## Verified facts the plan relies on (clean)

- The four vendored files are byte-identical to production: `diff -q` of `rag/nlp/synonym.py`, `rag/nlp/search.py`,
  `rag/llm/rerank_model.py`, `rag/utils/qdrant_conn.py` against `/home/jo/rf/ragflow_p1` reports no difference.
- `qdrant_conn._build_filter` (545-561) turns a scalar `must_not` sub-value into `FieldCondition(MatchValue)`, and
  `_matches_condition` (471-482) / `_match_field_condition` (452-458) reject `field_value == ""`. Missing fields are
  not rejected on either side, so store and memory agree.
- `textSearchLeaf` is used only by `checkHybrid` (shapes.go:570/573) and `checkDenseOnly` (597); scrolls, hydration,
  groups and vision use other leaves. Sparse-only text queries are not admitted today (`checkQuery` 507-511), so the
  admission change is correctly scoped.
- S21 hydration (`_fetch_text_chunks_by_ids`, search.py ~888-901) and `fetch_chunk_vectors` pass `[]` match
  expressions, so they take the scroll branch and never get the clause. `_knn_scores` (1738, a by-id dense query)
  runs only on the ES branch (search.py:2541-2548), not on Qdrant.
- Visual-graph and GraphRAG rows carry JSON `content_with_weight` (visual_graph.py:1314-1556), so the clause does
  not touch them.
- `search.py` 1470/1587-1598 and `synonym.py` 79-101 match the plan's description.

## Findings

### R-1 (High) — `a_qdrant_p4` cannot pass with the clause, but §3.3/§6.3 expect it to pass

- Plan: §3.3 "P4 … Gate (d) and `a_qdrant_p4` expect equality"; §6.3 F-Q-21 "`a_qdrant_p4` and gate (d) pass with
  the re-keyed F". Code: `q1e_driver.py:3288-3296` (`a_qdrant_p4 = gate_a_qdrant(T4L, T4P)`), 2718-2737,
  2811-2881.
- Defect: `a_qdrant_p4` compares the raw POST bodies each side sent in P4. The lab's text bodies carry the clause,
  production's never do, so the multisets differ on every case. `input_attribution` then fails each pair: either
  "equal inputs, different body" or, because the clause changes the length of the `must_not` list,
  `body_difference` returns `None` ("the difference is not in string values"). The plan only re-keys F, which makes
  production's *answers* match. It does not normalise the *bodies* `a_qdrant_p4` compares.
- Failure scenario: every one of the 23 re-run cases gets `a_qdrant_p4 = failed`. Because of the rule at 3293-3296,
  every P2 `downstream` row then becomes `failed` too. Every document_ids case's `fq16` lf_gate (3343-3348) fails,
  and the F-Q-21 acceptance fails on its own success.
- Fix: put the clause normalisation in one helper (strip exactly one
  `{"key":"content_with_weight","match":{"value":""}}` from each dense/sparse leaf of a text-collection
  `points/query`; refuse anywhere else). Apply it to the lab bodies before *both* `gate_a_qdrant` calls (P2 and
  P4), including inside `input_attribution`'s `inputs()` multiset, and record per case how many clauses were
  stripped as the F-Q-21 row's evidence. Pin it: P4 with the clause passes, and a second differing byte still fails.
- VERIFIED.

### R-2 (High) — the P2 gate (a) deviation rule ("any other difference stays a failure") wrongly fails differences that follow from the clause

- Plan: §3.3 gate (a) bullets ("no other byte differs … Any other difference stays a gate (a) failure"). Code:
  `gate_a_qdrant`/`input_attribution` (2718-2881); search.py:1565-1571 (S16 retry).
- Defect: in P2 the two sides get different text answers by design (production returns the empty-content points).
  So later bodies differ legitimately:
  - neighbour, group and S25 bodies built from the fused hits;
  - an S16 `doc_id` scroll the lab sends because its filtered query now returns `total == 0`, where production's
    unfiltered query returned only empty-content points. That shows as an *unpaired* body, which
    `input_attribution` always fails (2854-2856).
  The plan's rule makes all of these failures. It also does not say whether the clause-normalised bodies feed the
  existing `downstream` attribution.
- Failure scenario: doc-scoped cases (`mus-q1-doc-r0`, `tcm-q1-doc-r0`) or any case whose fused top-N changes fail
  gate (a) in P2 although the only cause is the asserted clause. V3 count flags for the extra S16 call are labelled
  `unexplained` (`v3_explained`, 3364-3381).
- Fix: specify that gate (a) first normalises the clause (R-1 helper) on bodies and inputs, then runs the existing
  attribution unchanged, so `downstream` (gated by `a_qdrant_p4`) covers the effects. State how an unpaired
  lab-only S16 scroll is attributed: allowed only when the lab's preceding text answer was empty and production's
  was all empty-content points, judged from the stores. Add V3 handling for that call.
- VERIFIED (attribution code). That an S16 trigger difference occurs in the 23 cases is SUSPECTED.

### R-3 (Medium) — F-Q-21's predicate `content_with_weight == ""` is not the defect predicate; it also drops chunks that have their own meaningful vector

- Plan: §3.2 "Payload condition … the existing payload field marks emptiness exactly". Code:
  `common/string_utils.py:134-145` (`chunk_embedding_text`); `api/apps/restful_apis/chunk_api.py:1345-1349, 1386-1390`
  (the chunk update sets `question_kwd` and re-embeds from `_chunk_embedding_text`).
- Defect: the shared vector arises when `chunk_embedding_text(question_kwd, content, artifact_label)` returns
  `"None"`, that is, when there are no questions, no label, and the content is blank *after `strip_markup`*. The
  clause uses only `content_with_weight == ""`. So it:
  1. excludes empty-content chunks that have questions or an artifact label. Their vector is built from that text,
     and they are legitimate evidence;
  2. misses chunks whose content is markup-only (for example `"<br>"`), which still get the `"None"` vector.
- Failure scenario: a user opens a caption-less figure chunk in the chunk editor and adds questions so the figure
  can be found (`PUT …/chunks/<id>` with `questions`). The chunk is re-embedded from the questions, but every text
  similarity query still excludes it because `content_with_weight` stays `""`. The edit silently does nothing for
  retrieval. Today's data has no such rows (§3.1), so the regression appears only on new edits.
- Fix: use a predicate that follows `chunk_embedding_text`'s inputs. Example: a nested `must_not` filter
  `{must: [content_with_weight == "", question_kwd empty, artifact_label empty]}`. Measure on both stores how
  `is_empty` treats `""` and `[]` for those two fields. The gateway then admits exactly that nested shape. If the
  plan keeps the simpler clause, it must state limitation 1 as a recorded loss, pin it with a test, and add a data
  gate counting empty-content rows that have questions or a label (0 today).
- VERIFIED (code paths). The size of the markup-only gap is not measured.

### R-4 (Medium) — the `_make_point` whitespace normalisation rewrites content bytes, misses the update path, and the Go refusal turns parser output into an ingestion failure

- Plan: §3.2 "Ingestion-side guard". Code: `vision_sidecar/CANONICAL.md:25` (chunks keep "content bytes",
  "including empty strings"); `qdrant_conn.update` (1586-1640) writes payloads without `_make_point`;
  `forkindex/gateway.go:713-742` `checkUpsert`.
- Defect:
  1. Rewriting `"  \n"` to `""` in the store adapter makes the indexed payload differ from the canonical chunk, and
     it hides the producer case instead of surfacing it.
  2. Chunk edits go through `update()`, not `_make_point`, so "the invariant the query condition relies on" is not
     actually enforced for future data.
  3. The Go `checkUpsert` refusal rejects the whole upsert of a document whose parser legitimately emitted a
     whitespace caption. That converts a ranking defect into a failed ingestion.
  This is two mechanisms for one invariant, and neither covers all writers. `update()` was read through 1705: it
  writes through `overwrite_payload`/`upsert` (1689-1698) on the mutated payload, never through `_make_point`.
- Failure scenario: a Docling picture whose `caption_text` is `" "` becomes `content_with_weight " "`. Today the
  sidecar would silently store `""`. With a regression, Go would refuse the document's index attempt. An edited
  chunk set to whitespace is stored as is and never excluded.
- Fix: drop the rewrite. Surface whitespace-only rows instead: an INFO count in `insert()`, and a data gate
  (whitespace-only count per dataset, 0 today) next to the empty-content gate. Either extend the query predicate
  (R-3), or record whitespace-only rows as a stated limit. If a Go check is wanted, log and count at the gateway
  instead of refusing, or have the operator rule explicitly that such documents must fail.
- VERIFIED.

### R-5 (Medium) — a refused image on an empty-text candidate becomes a deliberate empty-text `/score` document whose acceptance is unverified

- Plan: §1.3 step 2 ("send the document with its text part only … the slot count stays"). Code: search.py:2066-2091
  (a candidate with no text and no image is skipped; one with an image and empty text is sent);
  rerank_model.py:364-372, 541-542; `_scores_from_vllm_score_response` (471-495, one finite score per submitted
  document, else raise).
- Defect: today an empty-text document `{"content":[{"type":"text","text":""}]}` reaches `/score` only through the
  silent `_encode_image_for_jina` failure path (541-542). The plan turns it into a deliberate path for every refused
  image on a candidate without OCR text. Nobody has checked that vLLM accepts that document, and its score has no
  meaning. F-Q-21 makes such candidates plausible, because vision hits hydrate exactly the caption-less,
  empty-content figure chunks, giving `text == ""` plus `img_id`. (The two refused images in `psy-q7-r1` do have OCR
  text, `rerank_400_degenerate_images.json`.)
- Failure scenario: a degenerate crop from a caption-less figure reaches rerank through vision hydration. Either
  vLLM answers 400 for the empty document, and the whole query falls back to RRF again (the bug F-Q-19 fixes), or it
  scores the empty string and the candidate's placement becomes arbitrary.
- Fix (choose one placement; both keep the refusal counted):
  1. in search.py, where the image is already a PIL object: a refused candidate without text takes the existing
     "cannot score" path (keeps its position, no payload). This couples retrieval to the processor contract.
  2. in the adapter: leave the empty-text refused candidate out of `text_2` and map the scores back to the original
     indices. `_scores_from_vllm_score_response` must then expect the submitted count, and the caller must leave the
     skipped slot at its RRF position, not a zero.
  Either way, add a test for the empty-text refusal and add an empty-text document to the §6.2 step 7 live probe, or
  prove it is never sent.
- VERIFIED (code paths). vLLM's behaviour on an empty text document is SUSPECTED.

### R-6 (Medium) — the F-Q-19 row's evidence has no named source; the P2 exemption is defined two ways; the transform keying is the opposite of R9

- Plan: §1.4 row criterion 2 ("equals the set of indices the lab logged as refused … `images_refused == |S|`"),
  §1.4 "P2, a self-contained exemption … judged on R alone, without M", against §5.1 "the P2 non-2xx exemption scoped
  to exchanges that pass the F-Q-19 row". Code: `q1e_qdrant_proxy.py` header (R9 keys the *untouched* body and
  forwards the transformed copy).
- Defect: the lab's refused indices and `images_refused` exist only as sidecar log lines. No store or artifact that
  `compare` reads is named, so the criterion either cannot be evaluated or collapses to "the M body lacks images at
  S". Which P1 or P4 lab log counts is also unsaid. §1.4 and §5.1 give contradictory dependencies for the P2
  exemption. The plan says the transform "mirrors" R9, but it must key the *transformed* body (to hit M), the
  reverse of R9.
- Failure scenario: an implementer copies R9: it keys the untouched production body, misses M, and fails the case.
  Or the compare has no refusal evidence to read and passes on the body difference alone.
- Fix: name a durable artifact, for example the per-case sidecar stderr capture or a structured counter in the P1/P4
  lab result, and the function that reads it. Choose one P2 exemption rule (R-alone is self-contained, and the row
  still needs S ≠ ∅ in P4). Specify: key = transformed body, with the untouched body and the removed indices/sizes
  stored in T4H for audit.
- VERIFIED.

### R-7 (Medium) — the F-Q-20 evaluation is not exact: the fallback rule proves no cause, gate (d) does not gate content, and the gate rows are never reclassified

- Plan: §2.3 recomputation step 3 ("on the chunk content (which gate (d) already requires equal)"), fallback rules
  (i)/(ii), §6.3 F-Q-20. Code: `gate_d` (q1e_driver.py:3054-3081): only `CHUNK_SCORES` and `highlight` are gated;
  every other field, including `content_with_weight`, is only counted in `other_chunk_field_diffs`.
- Defect:
  1. The premise "gate (d) requires equal content" is false.
  2. Fallback (i)/(ii) accepts any difference that matches a pattern (a WordNet head of a token with more than 8
     heads, or a nested keyword) without showing that the recorded keyword lists produced it.
  3. The plan never says how a per-case `chunks[i].highlight` failure in gate (d) becomes `asserted_deviation`. The
     F-Q-16 precedent reclassifies through its own rows; this one needs the same.
- Failure scenario: a regression drops an `<em>establish</em>` that both sides' keyword lists contain. Fallback
  (i) accepts it as "synonym order", and gate (d) still reports the case failed. §6.3 "no new failure outside the
  registered rows" then cannot be decided.
- Fix: check content equality explicitly (from the recorded hits) before recomputing. Make the seed-pinned
  recomputation the only pass path: if it cannot reproduce, the row fails, and the fallback becomes diagnostic
  only. Define the gate-row reclassification (highlight diffs only, each reproduced) and pin it with a test that an
  unexplained highlight diff still fails.
- VERIFIED (codex finding 2/3, re-checked at 3054-3081).

### R-8 (Medium) — F-Q-20 breaks `test_retrieval_goldens.py`, which the plan does not list

- Plan: §3.2 mentions regenerating goldens only for F-Q-21's S2/S14 bodies. §6.2 step 2 lists the unit tiers, the
  lab-runtime pins and `test_vendor.py`. Code: `vision_sidecar/test_retrieval_goldens.py:186-201`
  (`self.assertEqual(moved, NOT_EXACT)`), `harness/gen_retrieval_goldens.py:1160-1161, 1321, 1454` (`HIGHLIGHT_NOTE`
  cases marked `exact: false` because the highlight follows the hash-ordered keywords).
- Defect: once the keyword order is deterministic, the highlight cases stop moving across seeds, so `moved` no
  longer equals `NOT_EXACT`. The seed-0 forward golden bytes also change wherever the old set order differed from
  the new order. The q1 worker tests (`test_canonical_query.py`, diffing against `testdata/q1_retrieval_goldens.json`
  through `q1_fake_gateway.py`) are affected the same way.
- Failure scenario: the F-Q-20 commit passes its own pins, but `test_retrieval_goldens` fails, or someone
  "regenerates" it without updating `exact`/`HIGHLIGHT_NOTE`, which hides that the cases became exact.
- Fix: in the F-Q-20 commit, set the highlight cases to `exact: true`, remove `HIGHLIGHT_NOTE` where it no longer
  applies, regenerate with the generator, and add `test_retrieval_goldens.py` and `test_canonical_query.py` to §6.2
  step 2. Do the same for F-Q-21's body changes in those goldens.
- VERIFIED (assertion and markers). That the highlight cases become seed-invariant is SUSPECTED: it is expected,
  but not run.

### R-9 (Medium) — mutant E-M1 survives its designated killer

- Plan: §3.4 E-M1 "killed by E1 (sparse prefetch)". Code: qdrant_conn.py:1421-1438 (hybrid runs inside
  `dense_expr is not None`), 601-631 (one `query_filter` for both prefetches), 1466-1480 (sparse-only branch).
- Defect: E1 is a hybrid search, so `dense_expr` is set and a dense-only guard still injects the shared filter into
  both prefetches. No planned test exercises `_query_points_sparse` on a text index, the `emb_mdl is None` lexical
  path at search.py:1501-1511.
- Fix: add E8, a sparse-only text search (`TEXT_LEXICAL` `MatchSparseExpr`, no dense) whose filter must carry the
  clause, and make it E-M1's killer.
- VERIFIED (also codex finding 4).

### R-10 (Medium) — the oracle-tree tests contradict the planned tree and the activation check

- Plan: §4.3 tests "the oracle tree differs from the live tree exactly in the four lab-changed files"; §4.3 step 2
  "harness files are the current ones". Code: `vision_sidecar/lab_imports.py` `activate()` (verifies `vendor/`
  against `BASE/manifest.json`, and `VendorFinder` refuses any `api/rag/common/…` import outside `vendor/`).
- Defect: the slice also changes `manifest.json`, `vendor_tool.py`, `test_vendor.py`, adds
  `test_prodbug_*.py`, etc. So a `git archive` of the whole pre-fix `vision_sidecar/` differs from the live tree in
  many more than four files. `activate()` checks the *oracle's own* manifest, so the oracle must keep the pre-fix
  manifest. Overlaying the current one (if "current harness files" is read broadly) makes it refuse to start. The
  oracle also freezes non-harness sidecar files (`canonical_bootstrap.py`, `lab_imports.py`) at the pre-fix commit.
- Fix: define the oracle as the current `vision_sidecar/` tree with exactly the four `lab_change` files replaced by
  the git blobs whose sha256 equals `fork_sha256`, and the manifest entries for those four restored to the fork
  digests. Then the test "differs in exactly the four vendored files plus the manifest" is meaningful, and every
  other current file, including the isolation, stays current. Otherwise, restrict the difference assertion to
  `vendor/` and state that the archived manifest is kept.
- VERIFIED. Clean on the related risk: `/ragflow` in the image's `PYTHONPATH` cannot shadow the oracle, because
  `VendorFinder` plus `verify()` reject any protected-root module outside the mounted `vendor/`.

### R-11 (Low) — the re-run block has 23 cases, not 25

- Plan §6.1: the table lists 2 + 4 + 6 + 6 + 5 = 23 distinct ids, all present in `q1e3/cases.json` (82 cases). The
  "~4 min" estimate is derived from 25.
- Fix: say 23, or name the two missing cases. A candidate is one rerank-on case whose vision branch hydrates a
  caption-less empty-content chunk, to show directly in the block that S21 hydration and citations still return
  those chunks with the clause in place.
- VERIFIED.

### R-12 (Low) — inaccurate claims and smaller gaps

1. §3.2 "the text-only scroll branch … `_text_score` already drops a zero text score": `_text_score`
   (qdrant_conn.py:393-410) sums over every `match_expr.fields` entry, including `title_tks`, `important_kwd` and
   `question_tks`. An empty-content chunk can therefore score above 0 through its title. The branch is unreachable
   from `Dealer.search` on Qdrant (search.py:1496-1500), so this is a wording fix: say "unreachable on the Qdrant
   path", not "drops a zero score".
2. §3.2 "Not applied to … S16": correct for the body, but the clause changes *when* S16 fires (search.py:1565-1571,
   `total == 0`). See R-2 for the comparison consequence. Document it in §3.6 Risks.
3. §2.4 S2: if the shared golden is generated by calling the fixed `Dealer.lookup`, S2 only detects changes, it does
   not check correctness. Generate it from `wordnet.synsets(tk)` order directly, independently of `lookup`.
4. §2.3/§5.4 seed verification: `canonical_bootstrap.isolate` clears `os.environ` (line 217), so the harness cannot
   echo the seed from the environment. Record in the ready frame the hash of a fixed string, and check that the
   recomputation child gets the same hash under the recorded seed.
5. No hiding problems, near F-Q-19, existing behaviour, a register candidate: `_encode_image_for_jina` returns
   `None` on any encode exception without logging (rerank_model.py:541-542). An `id2image` failure is logged at
   DEBUG only (search.py:2080-2085). Both silently degrade a candidate to text-only, the same symptom class as the
   refusal the plan now counts. List them under §7 "Findings outside this slice".
6. Line references: search.py payload append is 2090 (plan: 2091); the setdefault sites are 1588/1594 as stated.

## Not findings (checked)

- Core contracts for F-Q-19: the bound is a named constant with its source and versions cited (§1.3). Every refused
  image gets a WARNING, and each query gets a count (`images_refused`). Every other `/score` failure keeps the
  existing raise and the RRF-fallback WARNING (rerank_model.py:376-386 and search.py:2096-2115 are untouched by §1.3).
  This reviewer did not re-probe the 200 bound itself. That rests on the plan's §1.1 processor probe, and codex
  reports it matches the installed `smart_resize` source.
- Register line references: PB-1 342-395 is correct. PB-2 79-101 / 1470 / 1586-1598 is correct. PB-3's
  `tokenize_table` list branch is 1181-1196 (plan: 1180-1195), close enough. Use 1181-1196.

- §4.2 Go mutants via `bash build.sh --test <pkg> -run <pin>`: `build.sh` forwards extra args to `go test`
  (build.sh:862-879).
- §2.3 one-process claim: the only `os.fork()` in `q1e_prod_retrieval.py` (750) is the `--probe-sockets` negative
  probe, not request handling. `PYTHONHASHSEED` through `docker run -e` is read at interpreter start, before
  `isolate()` clears the environment.
- `q1e-model-host` runs on host Python 3.10 with Pillow 11.1.0, so the §1.4 transform can read image sizes there.
- The working tree shows `docs/develop/audits/go_query_seam_20261008/q1e_report.md` modified. Codex ran with
  `-s read-only`, its transcript has no write, and this reviewer wrote only this file, so the change comes from
  outside this review.

## Verdict

**ACCEPT-WITH-FIXES.** The three diagnoses are correct, the four vendored files equal production, and the fix sites
are the right owners. Amend the plan before implementation:
- the harness criteria (R-1, R-2, R-6, R-7, R-10) cannot be met or are not exact as written;
- the fix designs need changes (R-3, R-4, R-5);
- the test and golden coverage has gaps (R-8, R-9).

R-3 decides the size of the amendment. The nested predicate rewrites §3.2-§3.4, the `shapes.go` admission shape,
the R-1 normaliser and the F re-key. Keeping the simple clause as a recorded loss costs a paragraph and a data gate.
Either way the amended plan goes back to review before implementation (plan §7 already requires this), so in
practice ACCEPT-WITH-FIXES and REWORK lead to the same next step.

Codex's own verdict was REWORK, based on its findings 1-6 (all included above as R-1, R-7, R-9, R-10 and R-11).
This reviewer judges them amendable within the plan's structure.
