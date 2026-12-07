# Review r1: register U0-X edit (uncommitted diff of production_bug_register.md), 2026-12-06

Reviewer: codex gpt-6.2-sol (profile: default), findings verified in-model against the u0 worktree (HEAD 6e707ad8d).
Codex raw output: /tmp/claude-1000/s/004976791175/scratchpad/codex.out (Codex verdict REVISE).

## Impact checked
Docs diff; impact = every register location of each moved id (grep over lines 34-460, plus entries).
- RC-489 A→B: A provisional line 94 (annotated), A list 189 (annotated), B list 208-210, moves para 165, entry 8651.
  NOT annotated: triage 105 ("RC-488, except ... F45 (RC-489)") and RC-488 entry 8581 ("F45: RC-489, A, provisional").
- RC-369, RC-213, RC-252, RC-255, RC-256, RC-488 G C→B: B list 208-209, moves para 165; C trigger list keeps each
  (367-368, 396-397, 386, 389-390, 392-393, 418-419) with a "now B" note. Precedent: RC-344, RC-408, RC-410, RC-141
  (this diff) were removed from the C trigger list on moving. Triage 105 still says "unit G (C)".
- RC-384, RC-433, RC-436 C→B: not in the C trigger list (registered after the pass; 50, 68, 69 are dated registration
  notes). B list + moves para + entries agree.
- RC-141 C→D: C trigger line removed; D list 429 added; entry 3363 says D. Consistent.
- No-move ids (RC-57 ... RC-498): moves para 168-169 lists all 18 no-move rows of u0x_triggers.md; complete.
- Cited vendored lines read at u0 HEAD: artifact_enrichment.py:158,163,1917-1944,1975; task_handler.py:920,993;
  cv_model.py:316,328-330,354,443-444; llm_service.py:402-405; vision_pipeline.py:6303; search.py:536,589-590,616-618,
  632,640,651,668-678; chat_model.py:1477,1619,2214,2274,2016-2020; server.py:101-103; qdrant_conn.py:1626,1861-1862;
  visual_graph.py:1931-1939; doc_metadata_service.py:941-942; Go enrich_failure.go:313,364-369; chat_fork.go:364.
  All say what the register says except the items below.

## Findings
F1. UNIT RC-142. DEFECT. REASON: entry + C-list line say only test_rc262 of the 12 api.apps pins runs and the others
  fail collection on `manager`; test_api_tier_defaults_rc278_279.py was never in the per-file --lab-services pass, it
  collected in the api batch and its 19 ids ERROR on the missing fixture test/testcases/configs.py. EVIDENCE:
  u0x_record.md:198-200; u0x/classes.tsv:132-134; absent from u0x/labsvc.after.list, present in chunk_api.after*.list.
  Also the shared file wire_contracts fails on a fixture, not `manager` (u0x_record.md:216-217). SCOPE: RC-142 C-list
  line (274-276) and U0 entry bullets (3389-3397). Conclusion "gap, not a pass" stays.
F2. UNIT RC-417. DEFECT. REASON: "its p8-p11 cells fail ... on both sides"; the pin is new in U0 (absent at 411318905),
  so it fails only on the after side; the both-sides failure is the detector's P1 cell. EVIDENCE: `git cat-file -e
  411318905:vision_sidecar/vendor/test/unit_test/rag/svr/test_backfill_turned_at_parse_inv316.py` fails;
  u0x_record.md:196-197, :251. SCOPE: register 7122-7124.
F3. UNIT RC-488 G / RC-489. DEFECT (Q2). REASON: triage 105 still classes RC-488 unit G as C and the RC-488 entry 8581
  still says "F45: RC-489, A, provisional", while the diff moves both to B; line 40 makes triage text win. SCOPE: 105, 8581.
F4. UNIT RC-369, RC-213, RC-252, RC-255, RC-256, RC-488 G. DEFECT (Q2), low. REASON: each now B stays under the heading
  "C, each with its re-check trigger"; earlier moves (RC-344, RC-408, RC-410) and RC-141 in this diff were removed from
  that list. EVIDENCE: lines 217, 367-368, 386, 389-393, 396-397, 418-419. SCOPE: those C-list lines (remove, or keep
  with an explicit convention sentence in the moves paragraph).
F5. UNIT RC-498. DEFECT, low. REASON: "so no probe runs between the deletes and the stamp clear" overclaims: the vision
  `search` after the text deletes and the member-stamp `search` each run `_collection_exists_strict` inside
  QdrantConnection.search. Only the explicit GC probe is hoisted. EVIDENCE: artifact_enrichment.py:1917-1927, :1985-1990;
  qdrant_conn.py:1626. SCOPE: register 8820-8821 (narrow to "no explicit GC probe"; the member-stamp search raise is a
  residual the next bullet does not name).
F6. UNIT RC-489 (moves para). DEFECT, low (Q3). REASON: line 165-166 says all go to DONE at the U12 deploy; RC-489 also
  needs its lab cell (u0x_record.md:237, :276; B list 210 and entry say so). SCOPE: line 166.
F7. UNIT RC-392. NIT. REASON: `:2214` (GoogleChat claude branch) never yields deltas, so its tail does not "repeat"
  one; LocalLLM's tail `:1522` is omitted. EVIDENCE: chat_model.py:2207-2214. SCOPE: the cited lines in 9430-9431.
F8. UNIT RC-252. NIT. REASON: C-list line 386-387 says "fixed in the U0 vendor ... DONE at U12" without the entry's
  caveat that no run evidences it (u0x_record.md:240). Bytes do carry the fix (chat_model.py:2016-2020). SCOPE: 387.
F9. UNIT RC-308. NIT. REASON: "no timeout and no max_retries" = no explicit setting; the SDK defaults apply (600 s,
  connect 5 s, 2 retries; .runtime/vision/site-packages/openai/_constants.py:9-10). SCOPE: 5831-5832 wording.
F10. UNIT RC-270. NIT, SUSPECTED. REASON: "(relayed to prod, 2026-12-06)": u0x_record.md:280 only instructs the relay;
  no record of it found. SCOPE: confirm or drop.

## Verdict
APPROVE WITH CHANGES: F1-F6 are factual or class-consistency fixes inside the diff; no class move is wrong.

## Lead disposition (2026-12-06)

All ten findings were verified and applied before the commit:
- F1, F2 and F5 were confirmed against `u0x_record.md` and the u0 worktree. F2 was confirmed with
  `git cat-file -e 411318905:…/test_backfill_turned_at_parse_inv316.py`, which fails.
- F3 and F6 are applied.
- F4 is applied by its second option. The moves paragraph now states the convention: the C-list lines stay, with a
  B note, as RC-377 and RC-479 already do.
- F7, F8 and F9 are applied. F9 was checked against `openai/_constants.py:9-10`.
- F10: the parenthesis is dropped. The RC-270 relay goes to prod after this commit.
