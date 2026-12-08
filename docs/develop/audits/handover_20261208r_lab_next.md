# Handover 2026-12-08r (lab session): layer-7 round 2d gated + snapshot, Neon r2 SHIP (cap closed); next C46 design review

Supersedes 08q. Read 08n for everything 08q and this file do not replace ("Binding carried forward", the snapshot
recipe, the index danger, the web gates).

## State
- **The merge is still uncommitted** in `/home/jo/rf/ragflow_go-wp17` (HEAD `72032afa8`, MERGE_HEAD `43ee1ef65`).
  Working tree == index == tree `99d12454f` == `refs/wp17/u3-l7r2d^{tree}` (snapshot `f7d0f316c`).
- **Round 2d done** (record: `inputs/u3/report_layer7_r1.md` "Round 2d"; logs `l7/r2d/`, lead gate `l7/r2d_lead/`):
  F1 Go golden bit sweep, F2 hook pin (second type, literal values), all mutants red, controls green. F3(3) stopped on
  "differs" (v1.1.0 adds an `@/ee` `parser_config`, absent under the CE stub); lead ruling Q-13 (a): the lead
  reworded the comment (`dataset-creating-dialog.test.tsx:21-23`). Lead gate re-run on `99d12454f`: jest 32/2534 red
  == known-red at suite›test (C-locale compare), tsc new = the 5 root-A lines, Go golden PASS.
- **Neon r2: SHIP** (`review_l7_neon_r2.md`, commit `676e58422`). 146 s, 0 web searches, tree unchanged. The
  layer-7 review cap is closed with no recorded gaps. Neon setup reused: copy `settings.json`, `brief_r2.md` and
  `neon_extract.py` from `/tmp/claude-1000/s/885705030627/scratchpad/{neon/,}` if still there (volatile).
- **08n item 4 sweep done** (`l7/lead/notes.md` "08n item 4 sweep"; notes `l7/r2d_lead/sweep_vlm_readers.md`):
  - Go saved-setting readers are alias-tolerant (`types.go:162`: vlm/vision/image2text -> Image2Text).
  - **Open:** vendored `chat_api.py:543-547` `_llm_model_type` maps a saved `vlm` to `chat` (callers :807/:994/:1089).
    Reach unproven (Go owns `--api`; no canonical module imports chat_api). Prove or refute a lab call path at U3 end
    (call-path rule, memory `feedback_lab_reach_is_call_path.md`); if reachable it is a merge regression.
  - Also UNCLEAR: `dialog_service.py:5384-5426` `"vision" in resolve_model_type(llm_id)` (catalog side).

## Next, in order
1. **C46:** Neon design review of `inputs/u3/c46_web_design_draft.md` (items 2-3 closed in 08q; still open: the pin
   table review and the `canReadWikiPage` seam decision, lead leans carry). Then an implementer with pins and
   mutants. The implementer hold is lifted (2d + Neon r2 done).
2. 08n items 4-5: rest of U3 (browser smoke of the VLM picker, fork settings headings, single upstream Save; the
   chat_api reach check above), then the diff review. The U3-end bundle copy must include `docs/references/`. Delete
   the scratch copies under `l7/r2c/` (about 1.7 GB) at U3 end. Remove the `web/node_modules` symlink before the merge
   commit.

## Notes
- `AGENTS.md` in the main checkout has an uncommitted modification from before these sessions. Not ours; left alone.
