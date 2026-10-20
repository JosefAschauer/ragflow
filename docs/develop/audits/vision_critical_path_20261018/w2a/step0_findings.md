# W2a step 0, run 1 (2026-10-20 07:10-07:24 UTC): FAIL, findings

Run: `docker compose -f docker/compose.w2a-step0.yml run --rm step0` on main `bc5c54112` (merge of
`lab/w2a-step0` 241b143f5). Evidence: `w2a/step0_run1/*.txt` (summary, turns, chat calls, SQL, store, probes, RSS, stub,
worker milestones). No paid call by construction and by evidence: egress probes 341/341 in their wanted state before
and after; the worker reached only the loopback stub (`127.0.0.1:18091`) for chat. Secret scan of the evidence: no
OpenRouter key, no DB password.

Worked: loader start-up in 23.7 s; masked-column set as §0.1 predicts; D13 provenance = the seven copied maps'
sha256; positive rerank control 200 (score 0.9845); turn 1 ran end to end with 27 stub calls (G1 25 + Stage-2 1 +
faithfulness 1), its answer kept `[ID:n]` citations, the reference has 54 chunks and `faithfulness_verdict`
passed/not skipped; S31 (`OutlineCatalog.get`) covered, S33 not reached.

## F1 — evaluator reads "final" wrongly (harness defect, verified)

`w2a_step0.py` `final_payload` keeps only stream events with `final: true`. The fork's rule is `is_final =
ans.get("final", True)` (`conversation_service.py:193`): an event without the key is final. Turn 1's single event has
none, so the evaluator reported "no final reference / verdict missing / no citation" for a turn that meets those
criteria. Fix: the fork's default, plus a pin per cell (key absent, true, false).

## F2 — section-group assembly dominates the turn (lab-observed; production exposure likely, not measured)

Worker milestones: between "Continuation pull-in" and "Evidence trace [selected]" (that is
`assemble_section_groups`, invariant 162, `dialog_service.py:1925-1930`) turn 1 spent 163 s and turn 2 558 s; turn 2
then hit the 600 s cap with 21 stub calls (G1 20, Stage-2 1). Store log: 202 / 647 `points/scroll` on the TCM text
collection, 198 / 644 distinct bodies, serial (max 1 in flight), mean 0.79 s; 460 of turn 2's bodies are the
~434-byte single-page `PageChunks` fetch (`section_evidence.py:68-90`, lazy `get(page)` during the section walk).
Each is a filter-only scroll on `doc_id` + `page_num_int` + `available_int`, none of which has a payload index in lab
**or production** (both collections index only `content_with_weight`, `text_lexical_generation_kwd`), so each is a
full scan (lab 0.56-0.73 s, production 0.48 s warm, measured with the same body). Code (`section_evidence.py`,
`sections.py` byte-equal) and data (per-document point counts and all 63 doc-meta outlines equal) match production, so
production's TCM dialog should pay the same per scroll. Not measured: production's log has no non-reasoning turn of
dialog `7e44d1a3…` after invariant 162 landed (2026-09-26); the 2026-09-26 production turns showing ~0 s for this step
are dialog `844279ca…`. Candidate production performance defect (register entry after one production-shaped
measurement); the lab fix and the production fix are the same (payload indexes or a batched page fetch).

## F3 — no answer-shape call in the lab (open)

Lab logs `shape=unclassified` / `not_candidate` on both turns; production (dialog `844279ca…`, 2026-09-26) logs
`Answer-shape classification (invariant 158): shape=focused`. The 0-1 classifier call is part of the 27-28 baseline,
so the lab's 27 may be one short. Cause not yet traced (`dialog_service.py:1720-1754` gating).

## F4 — `huggingface.co:443` attempts (8, turn 1, blocked)

httpx attempts to `huggingface.co:443` around the SPLADE load ("Loading SparseEncoder model from
naver/splade-v3-distilbert"), refused by the worker's allow list and the topology; harmless here, but a hub check that
escapes `HF_HUB_OFFLINE`. Source not traced.

## F5 — baseline attribution to re-check

The 2026-09-26 production turns used for "27-28 paid calls per non-reasoning first turn" include dialog
`844279ca…`, not only TCM's `7e44d1a3…`. The baseline section of `w2a_design.md` says "TCM-class"; whether that
dialog shares TCM's datasets and settings decides whether the count transfers.
