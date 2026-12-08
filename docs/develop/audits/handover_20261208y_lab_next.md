# Handover 2026-12-08y (lab session): U3 browser smoke done; next is 08v items 2-6

Supersedes 08x "Next 1". The rest of 08x, and 08w, 08v and 08n, still hold. Read 08w first.

## Session ownership (open, operator to confirm)
- A second lab session, **ragflow-go-88**, was running at the same time as this one (ragflow-go-35).
  - 88 asked for a write hold, then stood down and said this line (08x chain) is the main lab line.
  - The operator has not confirmed which session stays. This session resumed writing on 88's word: the UI Save, the
    fixture delete, the stub end, the container removal, and the register (commit `783f89393`).
  - Confirm that 88 is closed before more register writes.
- **Prod relays now come to this line** (88 told prod "Ragflow Prod fixes" so). Use the light treatment (08w A).

## Done this session (record: `inputs/u3/report_c46.md`, section "Browser smoke"; commit `783f89393`)
- **C46 checklist: all PASS** in real Chrome on a throwaway `:13001` nginx serving the `a8806fc13` bundle (now
  removed; `:13000` untouched):
  - the version view is not editable;
  - a link from the version view, and Back;
  - a re-select from the version view and from the error state;
  - Save → modal → new history entry.
- **Paint:**
  - F2 and F-a were never in the DOM.
  - **Q-1 paints on Back → RC-581 (C).** The evidence is the trace dry run plus screencasts. The 10-rep runs were not
    solo, so they only corroborate.
- **Layer 7:**
  - fork settings headings PASS;
  - one Save in the create dialog for both kinds PASS.
  - **Deferred to the U13 post-deploy smoke (part of U3's DONE):**
    - the VLM picker list: the pre-merge binary's chat detail has no `user_id`, so the models request never fires;
    - the datasets total: the binary sends `total_datasets`, and the web reads `total`.
- **Cleanup:**
  - stub run `c46wiki3` ended: 4 requests, 4 hits, 0 misses;
  - fixture dataset, canvas and group deleted.
  - **Orphan rows left in lab MySQL on purpose** as RC-582's evidence: 5 `file_commit`, 5 `file_commit_item` and 1
    `knowledge_compile_docs` row for dataset `74bc304c…`.
- **Register:**
  - RC-581 (C) and RC-582 (C);
  - RC-577 gained prod's reach answer (WebDAV and Google Drive are on the lossy path; class D unchanged).
  - **The next free number is RC-583.**
- **Scripts:** `/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/l7/smoke_browser/` (`common.py`, `s1`-`s6`).
  - Lesson: run one browser job at a time. Each logs in as tcm-copy, and a second login sends the first to `/login`.
  - Never `pkill -f` a pattern that the shell command line also contains: it kills the caller.

## Next, in order (08v items 2-6)
1. **The open reach checks:** `chat_api.py:543-547` and the `dialog_service.py` UNCLEAR item (08v item 2).
2. **The U3-end bundle copy**, including `docs/references/`. Delete `l7/r2c/` (about 1.7 GB) if it is still there.
3. **The U14 L-section entries** in `go_lab_rebase_prompt.md`, written in the merge commit (08v item 4).
4. **Remove the `web/node_modules` symlink** before the merge commit.
5. **The U3 diff review.**
   - Prod reports Neon (agy) out of quota until about 2026-12-12 23:00Z (memory `feedback_neon_default_reviewer.md`).
   - The reviewer for the lab is the operator's call: Codex sol is prod's fallback.

## Not committed here
- `AGENTS.md` was already modified when this session started (not this session's change); it was left unstaged.
