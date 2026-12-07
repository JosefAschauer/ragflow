# Lab handover 2026-12-07 → next lab session

Supersedes `handover_20261206o_lab_next.md`. Its item 1 (the register edit) is done. Its items 2 and 3 carry
forward. Its "Facts learned", 06n's "Facts learned" and 06m's "Facts and caveats" stay binding in full.

## Done this session (register edit; all on `spike/go-qdrant-rc1`, not pushed)

- **`4deaf81d5`: the U0-X fired triggers are answered.**
  - Moves:
    - RC-489 A → B.
    - RC-369, RC-213, RC-384, RC-252, RC-255, RC-256, RC-436, RC-433 and RC-488 G C → B, all in P-RC267/U0 and
      DONE at U12. RC-489 also needs its lab cell first.
    - RC-141 C → D (the C-list line was stale).
  - 18 entries got their trigger answer with no class move.
  - Review: `audits/register_u0x_20261206/review_sol_r1.md`, APPROVE WITH CHANGES; F1-F10 applied.
  - Convention: the C-list lines of the C → B ids stay in place, with a B note, as RC-377 and RC-479 do.
- **The RC-270 relay** went to the prod session ("Ragflow Prod fixes"). It needs no reply unless prod re-targets the
  pin.
- **`1edc50b9a`, Unit 2:** RC-472 LIVE (prod 2026-12-06 18:46Z, `4ac209e1b`). The RC-472 entry, the RC-512..520
  common facts and the RC-486/487 extensions are updated. Real-MySQL interleavings stay UNVERIFIED.
- **`1edc50b9a`, Unit 3:** the twin records are in `audits/register_twin_20261206/` (four records and
  `review_sol_r1.md`, APPROVE WITH CHANGES; F1-F13 applied).
  - RC-522..531 (D): prod R3 items 3/4 and C3-F5b E1-E6, E8 and F5b-2.
  - RC-532 (C): Gemini thinking duplicate.
  - RC-533 (C): the Go think-tag comments credit the fork wrongly.
  - Extensions: RC-99, RC-119 (Go has no unlocked read), RC-480 (E7), RC-481 (E8 producer), RC-482 (E9), RC-484
    (R3 item 5), RC-485 (R3 item 1), RC-491 (E6 facts), RC-496 (R3 item 2 is the same) and RC-514 (F5b-1).

## Next (lab)

1. **Rebase `prc267/go` onto U0.** This is 06o item 2, unchanged; it binds the RC-489 lab cell and the Q4 probe cell
   with its mutant.
2. **Small register follow-ups**, docs only, one sol pass:
   - F14 of `register_twin_20261206/review_sol_r1.md`: re-read prod's per-item preconditions for RC-524, RC-526, the
     RC-482 extension and the RC-514 extension, and add what is missing.
   - The A list still says RC-417 is re-vendored "in R1 (open)", while its entry says FIXED and deployed
     2026-12-06 (R1). Decide A → DONE, and check the RC-477 residual first.
   - The tally table and `register_recount_20261204/recount.py` are stale past RC-432. The script already errors.
     Extend it only if the operator wants a current tally.
3. **Open, unverified Go questions (not entries):**
   - Does Go `deleteDocumentChunkImages` leak a `display_img_id`-only image (RC-485 extension)?
   - Can the unconditional `progress = 0` in `document_ingest.go:204-237` overwrite an in-flight task's progress
     (RC-528)?
   - Go `clearKBChunkNumWhenRerun` (`document_parse.go:611-619`) is dead code with the vendored E3 shape. Deleting
     it fits the legacy-is-liability rule.
4. **U7/U8 binding and the optional docs unit:** 06n items 4-6, unchanged.

## Facts learned this session

- The lab MySQL `document` table has no `run` column (read-only query, error 1054). So the `run='3'` → COMPLETED
  fallback in `dao/document.go:166-178` is inactive in the lab schema.
- Go `validateTransition` is in `internal/service/ingestion_task_service.go:782-806`, not under
  `internal/ingestion/`.
- The u0 audit files (`u0x_triggers.md`, `u0x_record.md`) exist only on branch `u0/revendor`. Cite them with the
  branch.
- 06m's prose summary of E6 mixed two shapes. Prod's E6 is the enrichment-only document skipped by the settle
  (enumeration `:195`). Read the enumeration itself, not the handover summary.
