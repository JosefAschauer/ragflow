# Grounding duplication / misattribution audit (read-only, 2026-10-21)

Tree: /home/jo/rf/ragflow_go @ aa4f4a4c9. D = vision_sidecar/vendor/api/db/services/dialog_service.py,
V = vision_sidecar/vendor/api/db/services/vision_pipeline.py. Production fork: /home/jo/rf/ragflow_p1 @ 01da3c8fc.
Analysis scripts (read-only, run with `python3 -I -B`): scratchpad/ana/g1.py (grounder replies), g2.py (parser
simulation vs Stage-2 prompt), g3.py (used_excerpts duplication/misattribution, lab and production), g4.py (final-answer citations).

Lexical method (everywhere below): tokens = lowercase [a-z0-9 + Latin-ext]{3,} after stripping HTML tags.
"containment(A in B)" = |tok(A) ∩ tok(B)| / |tok(A)|. A block is MISATTRIBUTED when containment in the chunk its
Evidence/Region number names is < 0.5 AND some other prompt chunk contains it at >= 0.8 (blocks < 8 tokens skipped).
A block is a DUPLICATE when >= 0.9 of its tokens are contained in a block carrying a DIFFERENT Evidence number
(g3) or coming from a different grounder reply (g1). Citation check (g4): tokens {4,} minus a small stop list, last
400 chars before each [ID:n]; flagged when containment in chunk n < 0.4 but containment in the Stage-2 evidence
blocks headed Evidence n >= 0.6.

---------------------------------------------------------------------------------------------------
## Q0 (operator, top priority): did a production-bug-register fix introduce this?

**Verdict: NO. The defect is pre-existing in production. It is visible in production turn records from
2026-07-13 onward, including the healthy-reranker date 2026-09-04. No register fix (PB-*, RC-*) and no fork
commit since 2026-08-25 changes the locator, the valid-region set, the parser or the merge.** VERIFIED. Details below.

### Q0-direct: production turn records show the same defect (VERIFIED)
Source: w2a/cases.json (production rag_flow.conversation, read-only SELECT 2026-10-19; contains production
used_excerpts = the Stage-2 grounded evidence, and reference chunks). Same g3 metric, applied to lab and production:

| case | PROD date (UTC) | PROD dup / misattr blocks (chars) | LAB W2a dup / misattr blocks (chars) |
|---|---|---|---|
| qi_blood_stagnation | 2026-07-13 | 33 / 29 (7,931) | 117 / 100 (49,120) |
| nieren_meridian_de | 2026-07-13 | 37 / 8 (6,730) | 10 / 10 (3,045) |
| citri_semen | 2026-07-15 | 18 / 14 (11,394) | 91 / 73 (55,003) |
| governor_vessel | 2026-07-18 | 4 / 4 (2,667) | 191 / 186 (60,006) |
| insomnia_acupoints | 2026-07-19 | 2,388 / 139 (17,069) (2,418 blocks) | 87 / 85 (22,296) |
| stomach_meridian_chart | 2026-07-19 | 1 / 0 | 6 / 6 (9,262) |
| herpes_table | 2026-07-03 | 0 / 0 | 165 / 144 (56,513) |
| low_back_followup | 2026-08-05 | 1 / 1 (887) | 18 / 3 (3,080) stream; 2 / 1 non-stream |
| sinusitis_a | 2026-09-03 | 6 / 2 (286) | 21 / 5 (step1_run3); 19 / 14 (step23c non-stream) |
| sinusitis_b | **2026-09-04** | 24 / **32 (14,100)** | 8 / 5 (6,615) |
| lung_qi_herbs | 2026-09-20 | 8 / 3 (920) | 15 / 7 (7,193) |

Outlier: PROD insomnia_acupoints (07-19) has 2,418 blocks, 2,388 duplicates and 207,327 chars, an order of
magnitude beyond any lab turn. Its misattributed count is moderate (139), so most of the volume is repetition under the
SAME Evidence numbers, not cross-chunk relabelling. That fits the "text-only block cited by many batches" shape, or
a looping grounder reply, more than the locator walk. Which one it is was not determined (SUSPECTED). It shows
production producing extreme duplication in July either way.

Mechanism-identical examples in production:
- PROD qi_blood_stagnation (2026-07-13): one block, `[Evidence 4, Page 626 ...]`, is followed by blocks still
  headed Evidence 4 but carrying the text of chunks on pages 237, 278, 131, 268, 402, 213 and 15 (containment
  1.00 in those chunks, 0.18-0.41 in chunk 4). This is the same "walk the shared locator and re-head every excerpt
  with the batch's own region" pattern seen in lab replies n=15/22/23/24.
- PROD sinusitis_b (2026-09-04, healthy reranker): Evidence 23 carries pages 419/420/138/75 text (owned by
  chunks 30, 2 and 4). Evidence 0, a text-only block, carries image chunk 21's p421 text ("Spleen Qi Deficiency...",
  "Acute Sinusitis Wind-Heat...").
- Production final answers cite the wrong chunk too (g4). A flagged citation is one where the cited text is not in the
  cited chunk but is in that ID's grounded block: sinusitis_a 6/17, sinusitis_b 8/26, herpes_table 13/38,
  citri_semen 12/17, insomnia 2/30, lung_qi 2/47.

Caveat: production and lab ran different retrieval packages for the "same" question: other chunks, other dates,
other code eras (July production predates inv-158/160/162/163). How large the defect is per case therefore varies
and is not a like-for-like regression measure. What does carry over is that the defect is present, VERIFIED.

### Q0(a) production logs (read-only `timeout 60 docker exec ragflow_test`, ragflow_server.log{,.1}; logs start 2026-09-03)
| day | Grounding route | map-reduce | "not sent in this batch" | "Repaired grounded citation alignment" | "Reassigned EXPLICIT" |
|---|---|---|---|---|---|
| 09-03 | 3 | 3 | 0 | 2 | 0 |
| 09-04 | 9 | 6 | 3 | 17 | 0 |
| 09-08 | 2 | 2 | 0 | 2 | 0 |
| 09-18 | 14 | 14 | 4 | 53 | 0 |
| 09-19 | 2 | 2 | 1 | 0 | 0 |
| 09-20 | 1 | 1 | 0 | 11 | 0 |
| 09-21 | 3 | 3 | 0 | 5 | 0 |
| 09-24 | 6 | 6 | 5 | 16 | 0 |
| 09-25 | 27 | 27 | 97 | 105 | 11 |
| 09-26 | 23 | 23 | 26 | 53 | 15 |
| 09-27 | 2 | 2 | 0 | 4 | 0 |
| 10-05 | 2 | 2 | 0 | 7 | 5 |
- The earliest "not sent" in the retained logs is 2026-09-04 11:59:51 (region 710, then region 7 at 13:38 and
  region 213 at 17:18), one drop per turn. The earliest "Repaired grounded citation alignment" is 2026-09-03. VERIFIED.
  Older logs are rotated away, so 2026-09-03 is a retention limit and not the onset.
- Production config is the same as the lab's: `regions_per_batch=1 parallel=6 region_budget=25` on TCM turns
  since 09-03. VERIFIED (route lines).
- Multi-drop turns, the signature of a reply that walks the locator and numbers its items, start 09-24/25.
  Examples: 09-25 10:45 has 10 drops, sequential regions 41..50, the same pattern as lab reply n=25. 09-25 15:30 has
  41 drops with Region == Page number. These turns PREDATE inv-163's commit (09-26 11:08 UTC). The fork audit entry
  (vision_rag_phase1_audit.md:23429, "2026-09-26 — Invariant 163", "Live after the restart") and the design doc
  ("Status: fixed 2026-09-26") date its work to 09-26. This operator restarts before committing, so the commit time
  is only an upper bound. Pre-inv-163 for the 09-25 turns: SUSPECTED (likely).
- The log counts are only a LOWER BOUND. A block re-headed with the batch's OWN region, or with any text-only region,
  passes silently (V:4800-4802). The dominant failure in the lab (n=15/22/23/24) logs nothing. VERIFIED.

### Q0(b) code bisect in ragflow_p1 since 2026-08-25 (VERIFIED with git log -L / -S / per-commit hunk grep)
- `git log -L` since 2026-08-25 finds no commit on these functions: `_text_only_locator_blocks`,
  `_multimodal_locator_text_from_source_chunks`, `_parse_grounded_regions`, `_fallback_evidence_blocks`,
  `_reassign_explicit_evidence_to_owner`, `_locator_text_for_grounder`, `_join_locator_sections_preserving_secondary`,
  `_mixed_locator_token_budgets`, `_clean_multimodal_grounded_text`, `_best_locator_excerpt`,
  `_partition_image_specs_into_batches` and `_select_grounding_regions`. `-S` on `valid_regions_b`,
  `text_only_indices` and `_ground_one_batch` also finds nothing. No dialog_service commit since 08-25 adds or
  removes a line mentioning locator/text_only/valid_regions/_ground_one_batch/raw_parts/indexed_parts/evidence_summary_b.
  rag/prompts/vision_multimodal_grounding.md was last changed 2026-06-23 (13e49e849).
- Only one commit since 08-25 touches a related function:
  `5c2464567` (2026-09-13, enrichment slice 7, tier1 GROUP panel). It touches `_text_only_chunk_indices`,
  `_multimodal_evidence_summary` and `_has_image_eligible_evidence`, for GROUP chunks only, and is off by default.
  No register ID. It cannot explain the 07-13 production records.
- Commits that change the grounder's INPUT set, not the mechanism:
  - `4274aa7f4` + `78cb73de6` (2026-09-26, inv-163) removed `_focus_multimodal_grounding_chunks`. Its
    `preserve_selected_evidence` dropped low-topical-overlap TEXT-ONLY chunks from `multimodal_prompt_chunks`
    ("Text-only chunks ... still need topical support here, or they can swamp the visual extraction pass",
    pre-163 vision_pipeline.py:1421-1443). After inv-163 every ranked text-only chunk enters the shared text-only
    locator section and the valid set of every batch. This AMPLIFIES the defect (more and larger shared blocks) but
    does not create it: the 07-13 and 09-04 records predate it. SUSPECTED as an amplifier, VERIFIED as not the origin.
  - `295a82566`/`88fba8694` (09-25/26, inv-160) keep navigation pages (TOC/back-of-book index) out of retrieval.
    The lab qi turn contains back-of-book index pages as grounding regions/locator text: chunk 21 p614
    "Blood stagnation (Continued) entire body pain 55, 589 ...", chunk 22 p608 and chunk 13 p602 (4,180-char locator
    excerpts copied by n=15/22/23/24). If the lab path does not apply the inv-160 exclusion, the lab feeds the
    grounder much larger locator blocks than production now does.
    Checked: the persisted reference and selected_chunks carry no navigation field, so the records cannot settle it.
    The fork audit says the inv-160 backfill was committed per document: Yang done, Chen pending
    (vision_rag_phase1_audit.md:23302-23305). Peilin Sun's book is not named, so production may still retrieve its
    index pages too. SUSPECTED; needs a read-only check of navigation_kind_kwd on those chunks in both stores.
  - `58ec2954e` (09-25, inv-158, catalog only for enumerate) and `f3f9f399c` (09-26, inv-162, section groups) change
    the selected package, not grounding.
- The mechanism's origin (all fork commits, pre-August):
  - `4eb2dcadd` (2026-05-20, "Fix B" mixed-modality TextEvidence track): a shared text-only locator section with full
    content.
  - `16c75856b`/`51dda5f47`/`c2cf04307` (2026-06-21/22, "Slice 1" region-anchor parser): the valid set = batch image
    chunks ∪ ALL text-only chunks; no text-to-region check.
  - `ffc78c4b4` (06-22, Slice 2) and Slice 3 (parallel batches): concatenating merge with no dedupe.
  - `c4078808d` + `fee9a6ce2` (2026-08-19): the EXPLICIT reassignment, and logging of the drop body.

### Q0(c) lab vendored changes and fork commits in d0cfeec38 (VERIFIED)
- vision_sidecar/manifest.json lab_change entries on grounding files:
  - D (fork_sha256 a0365d41...) and V (fork_sha256 80d86769...): RC-24 timeout only.
  - rag/llm/chat_model.py: RC-24, comment only.
  - rag/utils/vision_rag.py: RC-24 setting.
  - Every other lab_change is PB-1..5, RC-13..18, RC-23 or F-Q-* on ingestion, retrieval or settings files and does
    not touch grounding.
  - Diff of vendor against fork d0cfeec38: D has 18 lines, V has 31, all timeout/`grounder_timed_out` lines. The
    grounding prompt .md and citation_attribution.py are identical.
- Production container code equals fork HEAD (sha256 of D/V/prompt in /ragflow-src matches `git show HEAD:`).
  The lab's V fork_sha256 (80d86769...) equals production HEAD's V. Between d0cfeec38 and HEAD,
  dialog_service changes only in the 4 F-Q-10 tenant-order lines (6f5cfe3c6, inv-180), and vision_pipeline does not
  change. So **the lab's grounding code is production's grounding code plus RC-24.**
- Fork commits after the healthy production turn (2026-09-04) and contained in d0cfeec38 that touch the grounder
  input: 5c2464567 (09-13, GROUP, off by default), 58ec2954e (inv-158), 295a82566/88fba8694 (inv-160),
  f3f9f399c/e5cc67ce1 (inv-162), 4274aa7f4/78cb73de6 (inv-163) and cc916f926 (inv-164, merge fixes, not grounding).
  All are in production HEAD, the container code and the logs: production ran inv-158..163-era code on 09-25..10-05.
  Deploy notes beyond that were not re-read. SUSPECTED for exact restart dates.

### Most likely "introducing commit"
- None in the register window. The mechanism dates from **Slice 1 (`51dda5f47`/`c2cf04307`, 2026-06-21/22)** combined
  with **Fix B (`4eb2dcadd`, 2026-05-20)**. Slice 1 makes every batch accept any text-only region and accept its own
  region with any text. Fix B gives every batch the full text of all chunks.
- For: production 07-13 already shows Evidence-N-carries-other-pages blocks.
- Against: no record before 06-21 was checked, so this rests on code reading (SUSPECTED for the exact origin).
- inv-163 (`4274aa7f4`, 09-26) is the most likely AMPLIFIER: it widens the shared text-only set (SUSPECTED; production
  multi-drop turns already exist on 09-25, before it).
- Not checked: a direct production DB SELECT for turns after 09-26. A credentials read was refused by the permission
  classifier. cases.json is the only production record source used.

---------------------------------------------------------------------------------------------------
## Q1 Mechanism (VERIFIED by code reading; line numbers are the vendored tree)
- D:2286-2338 builds `locator_text` ONCE per turn:
  - The main locator (D:2287-2299 → V:3780 `_multimodal_locator_text_from_source_chunks`) loops over ALL
    `multimodal_prompt_chunks` (V:3830). It emits up to 1-2 excerpts per chunk headed `[Page P | locator]`, with no
    region or chunk id.
  - The text-only section (D:2318-2332 → V:4686 `_text_only_locator_blocks`, region_anchor=True) adds one block per
    text-only chunk, headed `[Region idx | text-only]`. Its body is the FULL content unless trimmed by the per-block
    token budget (V:4728-4731).
  - D:2333 `_locator_text_for_grounder` (V:4567) rewrites `[Page P | locator]` to "(navigation hint — page P)".
- Per batch (D:2517-2528), `evidence_summary_b` is batch-specific (`image_specs=specs_b`), giving the
  `[Region N] image S | Page P` lines for the batch's own images only. `locator_text=grounder_locator_text` is
  IDENTICAL in all 25 batches. With regions_per_batch=1, each call sees 1 region's images plus every chunk's locator
  text.
- Valid set (D:2558-2563) = the batch's image chunk indices ∪ ALL `text_only_indices`.
- Parser V:4753 `_parse_grounded_regions`:
  - Splits on `[Region N | Page P | Identifier: ...]` (V:4746).
  - Drops a block only when N ∉ valid (V:4800-4802, log V:4815). The header's Page P is accepted as written: when it
    is present for an image region it is copied into `[Evidence N, Page P ...]` (V:4808-4815), not checked against the
    chunk's page.
  - There is NO check that the text belongs to chunk N.
  - `_reassign_explicit_evidence_to_owner` (V:4861) is the only post-parse ownership step. It acts only on
    `Identifier: EXPLICIT:` blocks whose current owner is a visual chunk. It may move a block only to another visual
    chunk on the SAME document page (V:4940-4944). It never touches text-only blocks (V:4911-4914) or
    NOT_APPLICABLE/MISSING blocks, and cannot move text to a chunk on another page. So a p265 paragraph re-headed as
    region 14 (p611) stays on 14.
- Merge D:2585-2600 joins the batch outputs with "\n\n------\n\n" and does no dedupe or ownership check. A text-only
  block cited by k batches enters Stage 2 k times under the same Evidence N (lab low_back_followup: 22 blocks,
  6 distinct N, 18 duplicates).
- Downstream checks do not catch it:
  - `citation_attribution` "Repaired grounded citation alignment" (citation_attribution.py:344) re-points answer
    citations by claim/evidence overlap. It compares claims with the grounded evidence, so misattributed evidence
    misleads it. To be confirmed in Q4.
  - The faithfulness verdict judges the answer against the same evidence: lab qi passed OK with all 9 citations.
- Observed shapes (lab qi, step23c):
  - n=15/22/23/24 (own regions 14/22/11/13) re-head the whole locator in order under their own number. All pass.
  - n=25 numbers locator items 1..26. Image numbers are dropped (17) and text-only numbers 1,3,4,5,16,21,23,25,26 pass
    carrying other chunks' text.
  - n=14 and n=20 put image-page content under text-only Region 1, which passes.
- Parser simulation (g2: valid = own ∪ text-only) keeps 143 blocks, exactly the 143 `[Evidence` headers in the qi
  Stage-2 prompt. The simulation reproduces the pipeline.

## Q2 Reach (step23c; also step23 and step1_run3 via used_excerpts, which equals the Stage-2 evidence)
Grounder replies (g1, step23c): qi has 160 blocks / 94,171 chars. 131 near-duplicate blocks (62,327 chars) and 120
exact duplicates (50,946 chars). 104 misattributed (50,216 chars, before the parser drop). Other turns: nieren
10/10, low_back 18 dup/3 mis, sinusitis_a 18/14, low_back non-stream 16/1.
Stage-2 input (g3 on used_excerpts), duplicates / misattributed:
- step23c: qi 117/100; nieren 10/10; low_back 18/3; sinusitis_a 19/14; low_back non-stream 2/1.
- step23 (no completion text, but used_excerpts and prompt exist): herpes_table 165/144, governor_vessel 191/186,
  insomnia 87/85, citri_semen 91/73, sinusitis_b 8/5, lung_qi 15/7, stomach_chart 6/6.
- step1_run3 sinusitis_a 21/5.
Final answer (g4 flagged citations / total): step23 sinusitis_b 4/30, herpes 1/10, stomach_chart 6/14,
insomnia 12/27, governor 10/32, citri 3/12; step23c low_back 1/6 and 1/7; qi 0/1 under g4 (its citation segments
are too short), but see below.
- qi, direct: the answer says Table 5.4 "is explicitly referenced in multiple sources" and cites
  [ID:2,6,8,12,13,14,22,32,44]. Only chunks 2 and 6 (both Peilin Sun) contain "Table 5.4". The other 7 cited chunks
  (other books) do not, yet their Stage-2 blocks carry the table text. Faithfulness: passed=True, OK. VERIFIED.
- "Acute and severe pain is usually caused by Excessive pathogenic factors": 1 chunk (index 0, p265),
  6 Stage-2 blocks, 42 occurrences in the turn record. VERIFIED.
- The downstream "Repaired grounded citation alignment" check does not catch it either (confirmed). The ledger is
  built from the parsed grounded text (`EvidenceLedger.from_indexed_evidence`, D:2906).
  `align_citations_to_claims` scores claims against `record.text`, which is the grounder's text
  (citation_attribution.py:194-206, 283-318). A misattributed block therefore makes the WRONG index look like the
  best match, and the repair can move a correct citation onto it. Faithfulness uses the same evidence.
  Both are blind by construction. VERIFIED (code).

## Q3 Production
- Code: identical except RC-24 (VERIFIED).
  - sha256 of /ragflow-src/{D,V,prompt} in ragflow_test equals `git show HEAD:` of ragflow_p1.
  - The lab's V and prompt equal fork HEAD apart from the RC-24 lines (manifest fork_sha256 80d86769... is HEAD's V).
  - D differs only by RC-24 and the inv-180 F-Q-10 tenant order.
  - Functions diffed and found unchanged apart from RC-24: `_ground_one_batch` minus its timeout lines, the locator
    block D:2283-2338, the merge, and `_parse_grounded_regions`, `_text_only_locator_blocks`,
    `_multimodal_locator_text_from_source_chunks` and `_reassign_explicit_evidence_to_owner`.
- Logs: see the Q0(a) table. Totals over 09-03..10-05: 136 "not sent" drops and 275 "Repaired grounded citation
  alignment".
- Production records (cases.json): the same misattribution, see Q0-direct.

## Q4 Control points (no design; for each: what it reaches, per CodeGraph callers / impact)
| # | Control point | Location | Reaches (callers / readers) | Tests pinning current behaviour |
|---|---|---|---|---|
| K1 | Grounding prompt rules (one block per region, never copy locator text under own region, cite text-only only when quoting it) | rag/prompts/vision_multimodal_grounding.md (rules 15/18/20/22) | rendered by D:2251 (base), D:2340 (single), D:2523 (`_ground_one_batch`), D:2658/2727 (single-call loop) | prompt-shape tests in test_dialog_service_prompt_sanitization.py; fork verify_vision_rebase.sh greps on rule 20 |
| K2 | Main locator membership per batch (all prompt chunks vs batch's own chunks) | D:2287-2299 → V:3780 (loop V:3830) | callers: async_chat D:2287 (grounder), D:2746-2760 condensed fallback (`cite_by_chunk_index`); tests test_multimodal_locator_text_* (prompt_sanitization :1431, :1457, :1511, :1541, :2398), test_source_chunk_locator_cite_by_chunk_index_heads_with_id (mixed :891) | those 6 tests (function-level; none pins that ALL batches share it) |
| K3 | Text-only section composition / size per batch | D:2318-2332 → V:4686 (`region_anchor=True`, full content when no `max_chars_per_block`) | async_chat only; tests mixed :929, :947, :966, :977, :1523, :1587, :1617 | budget-reservation pins :1587/:1617 (inv "text-only budget reserved before main locator") |
| K4 | Shared `grounder_locator_text` reused in every batch | D:2333 → D:2527 | `_ground_one_batch` (all batches), single call D:2340/2658 | none directly |
| K5 | Valid-region set per batch (`∪ text_only_indices`) | D:2558-2563 (batched), single call D:2734-2738 | `_parse_grounded_regions` V:4753 (drop V:4800-4802) | indirect: RC-24 flow pins test_dialog_service_final_answer.py:1409, :1477 (real async_chat, scripted grounder); parser pin mixed :531 asserts a text-only region in the set is accepted |
| K6 | Parser text-to-region ownership check (none today) | V:4785-4815 | callers: `_ground_one_batch` D:2567, single-call D:2739; tests mixed :531, :547, :602, :755 | :531 (accepts any text for a valid region), :547 (drop logging) |
| K7 | Post-parse reassignment scope (EXPLICIT + visual + same page only) | V:4861 `_reassign_explicit_evidence_to_owner` | callers `_parse_grounded_regions` V:4818, `_index_grounded_evidence` V:5013; tests mixed :563, :640, :650, :669, :691 | :640 (NOT_APPLICABLE stays on batch owner), :650 (never steals text owner), :691 (no cross-document) — these pin the narrow scope |
| K8 | Merge dedupe (none today) | D:2585-2600 (`"\n\n------\n\n".join`) | `pre_indexed_evidence` → Stage-2 evidence, `EvidenceLedger.from_indexed_evidence` D:2906 (ledger, citations, citation_attribution, faithfulness, persisted turn_state.evidence_ledger/used_excerpts, follow_up.py:725 reuse of prior ledger) | test_batched_grounding_* (mixed :830, :864) use `_simulate_batched_grounding` (mixed :810) — a STALE mirror of the pre-Slice-1 `[Image S]`/`_index_grounded_evidence` loop, not the live `_parse_grounded_regions` loop |
| K9 | Grounder candidate set (what becomes text-only/locator) | `multimodal_prompt_chunks` (prior audit C7); inv-163 removed the focus filter | kb_prompt, grounder, citations, reference payload | inv-163 pins in test_dialog_service_final_answer.py / test_vision_toggles.py (fork) |
| K10 | Downstream ledger-based checks (alignment repair, faithfulness) | citation_attribution.py:268-350; ledger D:2906 | every grounded answer | test_repair_grounded_citation_alignment_* (fork) |
Writers a new guard at K5/K6/K8 would reach: both grounding loops (batched D:2517, single-call D:2734-2739); the fallback blocks
`_fallback_evidence_blocks` (V:4970, called D:2577) which emit text-only/own blocks with chunk text (always owned);
`_index_grounded_evidence` (V:5013) legacy path. Prior audit's C1-C7 (grounding_text_audit.md Q5) remain valid; K4-K8 are additions.

## Q5 Was this designed?
- Shared full locator in every batch: introduced by Slice 2b `cbed66f0b` (2026-06-17), rationale "each batch is rendered
  with LOCAL slots 1..k (identical shape to the single-call prompt)" — the shape was kept identical to single-call; no
  statement about locator scope per batch. VERIFIED (commit message, diff adds `locator_text=grounder_locator_text` in the batch loop).
- Text-only regions valid in every batch: Slice 1 spec (ragflow_p1 docs/develop/vision_rag_json_citation_spec.md:62-64)
  says `valid_regions = {chunk_index for spec in specs/specs_b}` (NO text-only). The implementing commit `51dda5f47`
  (2026-06-21) wired `valid_regions={sent chunk_index} ∪ text_only` — stated in the message, no rationale. Implicit reason
  (code comment D:2555-2557 "plus the (shared) text-only chunks"): text-only chunks have no images, hence no batch of their
  own, and would otherwise never be groundable. VERIFIED (doc + commit); rationale SUSPECTED (inferred).
- The same spec lists the invariant "One block per region (no duplicate page+crop blocks)" (spec :67) and invariant 20
  requires "preserve global citation alignment" (vision_rag_rebase_prompt.md:1130). The observed behaviour violates both;
  merge "deterministic in-order concat" (rebase prompt :1185-1187) was designed, dedupe was never discussed.
- `regions_per_batch=1` (Slice 3 `81d712ca2`, 2026-06-22, default 0) multiplies the effect: with 25 one-region batches,
  25 grounder calls each see the full shared text. Production dialogs run with 1 since at least 2026-09-03 (route logs).
- No design text found that intends a batch to carry other chunks' locator text under its own region.

## Impact checked
- CodeGraph `callers` for `_parse_grounded_regions`, `_text_only_locator_blocks`, `_multimodal_locator_text_from_source_chunks`,
  `_locator_text_for_grounder`, `_reassign_explicit_evidence_to_owner`, `_fallback_evidence_blocks`,
  `_text_only_chunk_indices`, `_multimodal_evidence_summary` (results in Q4 table). Production callers are only
  `async_chat`/`_ground_one_batch` (and `_index_grounded_evidence` for reassignment/text-only numbering).
- Locals (`valid_regions_b`, `grounder_locator_text`, merge) read by grep in D (no symbol index for locals);
  ledger consumers D:2906, citation_attribution.py:268, follow_up.py:725.
- Serena not used (Go-only here).

## Summary table
| claim | evidence | status |
|---|---|---|
| No register fix (PB/RC) or fork commit since 08-25 changed locator/valid-set/parser/merge | git log -L/-S on 12 functions + per-commit hunk grep; manifest lab_change list; vendor-vs-fork diffs (RC-24 only) | VERIFIED |
| Production had the defect before the lab: misattributed grounded blocks on 2026-07-13 (qi 29), 07-15, 07-19, 09-04 (sinusitis_b 32) | cases.json production used_excerpts, g3 metric, examples | VERIFIED |
| Lab grounding code = production code + RC-24 | sha256 container vs HEAD vs manifest fork_sha256; diffs | VERIFIED |
| Mechanism: shared full locator in every batch + own region accepts any text + text-only valid everywhere + no dedupe | D:2286-2338, 2517-2528, 2558-2563, 2585-2600; V:4753-4818, 4861-4960 | VERIFIED |
| Lab qi: 104/160 grounder blocks misattributed; Stage 2 carries 143 blocks (117 dup, 100 misattr) | g1/g2/g3; parser simulation = 143 Stage-2 headers | VERIFIED |
| Misattribution reaches final citations (qi: 7 of 9 "Table 5.4" citations point to chunks without Table 5.4; faithfulness OK) | persisted answer + reference chunks | VERIFIED |
| "not sent" drops are a lower bound; own-region/text-only relabels are silent | V:4800-4802; lab n=15/22/23/24 pass | VERIFIED |
| Production logs: first "not sent" 2026-09-04 (log retention starts 09-03); multi-drop locator walks from 09-24/25 | log counts per day/turn | VERIFIED (retention-limited) |
| Those 09-25 multi-drop turns ran pre-inv-163 code | commit 09-26 11:08; audit/design dated 09-26; restart-before-commit habit | SUSPECTED |
| Slice 1 spec says valid_regions = {chunk_index in specs_b} (no text-only); implementing commit 51dda5f47 added `∪ text_only` with no stated rationale. A documented spec deviation at K5 | ragflow_p1 docs/develop/vision_rag_json_citation_spec.md:62-64 vs 51dda5f47 message and D:2558-2563 | VERIFIED |
| Origin = Fix B (05-20) + Slice 2b shared locator (06-17) + Slice 1 valid set (06-21) | commits + spec deviation | SUSPECTED (code history; no pre-July record checked) |
| inv-163 (09-26) amplifies by letting all text-only chunks into the grounder set | pre-163 `_focus_multimodal_grounding_chunks` source | SUSPECTED |
| Lab feeds back-of-book index pages (inv-160 should exclude) → larger locator blocks | lab qi chunks 13/21/22 index-page text | SUSPECTED (exclusion path not checked) |
| Downstream alignment repair / faithfulness cannot detect it (they read grounded text) | citation_attribution.py:194-318, D:2906 | VERIFIED (code) |
| test_batched_grounding_* mirror an obsolete loop, not the live parser loop | mixed :810-826 | VERIFIED |
