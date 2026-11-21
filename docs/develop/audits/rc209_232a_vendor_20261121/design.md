# RC-209 + RC-232a lab vendoring — design, 2026-11-21

Register RC-209 "Lab" and RC-232a "Lab" (prod: RC-209 fork `b3b6e1438`, invariant 250, deployed 2026-11-20;
RC-232a fork `606afdaa5`, invariant 251, deployed 2026-11-20). Branch `lab/rc209-232a-vendor`, worktree
`/home/jo/rf/ragflow_go-rc209` (the main checkout's `vision_sidecar` is bind-mounted live).

## Hard facts

- `b3b6e1438` is an ancestor of `606afdaa5`; `1d2360ebc` (RC-211, the lab's latest vendor commit) is an ancestor of
  both. Fork commits in range touching the 11 files, per file from its vendored commit to `606afdaa5`
  (`git log <vendored>..606afdaa5 -- <file>`): only `b3b6e1438` and `606afdaa5`. No later fork commit touches the code
  or prompt files (`git log 606afdaa5..HEAD`). So all 11 files are vendored at `606afdaa5`; `openai_api.py` and
  `test_openai_stream_no_duplicate.py` are byte-equal there to `b3b6e1438`.
- Lab state before: `dialog_service.py` at `1d2360ebc`; `answer_faithfulness.py`, `generator.py`,
  `test_dialog_service_final_answer.py` at `488e7379c`; `openai_api.py`, `answer_revision.md`,
  `vision_grounded_answer.md`, `test_openai_stream_no_duplicate.py` at base `22bb64331`. None is a recorded lab
  change.
- `vendor_tool.py update --commit 606afdaa5` with the 11 paths: updated 8, new 3 (`grounded_evidence_with_prior.md`,
  `test_rc209_answer_tail.py`, `test_rc232a_quote_off_grounded.py`); closure introduced 0, resolved 0, residue
  unchanged (`update_606afdaa5.json`); `tests_required` 173 files.
- Static-invisible closure (L71): fork `git diff --name-only 1d2360ebc 606afdaa5 -- test/ rag/ api/ common/` is
  exactly these 11 files. The new pins import `test_dialog_service_final_answer`, `test_evidence_unit_stage2_inv231`,
  `test_grounding_route_inv231` (all vendored), `section_evidence`, `follow_up`, `common.llm_call_kind` and the
  generator prompt constants (vendored; `GROUNDED_EVIDENCE_WITH_PRIOR_PROMPT` comes with this update).
- Line pins: lab line cites of `dialog_service.py`/`answer_faithfulness.py`/`generator.py`
  (`test_w2a_step0.py:115-121`, comments in `w2a_step0.py`, `answer_stub.py`, `test_answer_stub.py`,
  `test_canonical_index_chat.py`) are synthetic fixture strings or comments; `w2a_step0.call_site` keys on function
  names only (`harness/w2a_step0.py:487-494`). No lab pin asserts a line of these files: untouched.

## Lab runtime reach (what the port changes live)

- **OpenAI-compatible route:** Go owns `/api/v1/openai/<chat_id>/chat/completions` (`internal/service/openai_chat.go`)
  and refuses fork-profile chats by name before any model call (`ChatPipelineService.AsyncChat` fork guard,
  `chat_pipeline.go:281-295`, `dao.ErrForkChat`). The vendored `openai_api.py` is not on a lab runtime path; it is
  vendored so the copy stays byte-identical (L1) and its pins run. RC-209's defect therefore has no lab reach today;
  if the lab later serves fork chats on the OpenAI route, the Go emitter must send `answer_tail` as one
  `delta.content` chunk (recorded in the rebase prompt).
- **Fork chat route** (`POST /api/v1/chat/completions`, answer workers): `canonical_answer.py` forwards the client
  body as `**req` to `dialog_service.async_chat`/`rag_agent` (`quote` included; pin `test_a10_*`). So RC-232a's fix
  is live in the lab for `quote:false` turns and for dialogs with `prompt_config.quote=false`. A streaming final may
  now carry `answer_tail`: `canonical_answer.py` copies event dicts through (`format_answer`), and Go treats event
  `data` as opaque (`forkanswer/contract.go:221`, envelope keys only). The fork web client ignores the key, as in prod.
- **Seam signatures:** no lab code calls `revise_unfaithful_answer`, `_compose_grounded_evidence` or the prompt
  renders directly; the new `citations_off` parameter has a default.

## Unit

- Input: fork `606afdaa5` blobs via `vendor_tool update` (done in the worktree).
- Edits (lab-owned files only): `test_vendor.py` `RC232A_COMMIT`; `PER_FILE_COMMITS` moves `dialog_service.py`
  (from `RC211_COMMIT`), `answer_faithfulness.py`, `generator.py`, `test_dialog_service_final_answer.py` (from
  `RC144_COMMIT`) and adds `openai_api.py`, the three prompts and the three other test files (11 entries).
- Docs: L79 in `go_lab_rebase_prompt.md` (and L71/L76 counts amended); register lab status RC-209, RC-232a; ledger;
  handover.
- Output: merged branch, api/ingestor/admin recreated.
- Failure state: any gate failing → no merge (or the merge reverted and the services recreated on the previous tree).

## Gates

1. `vendor_tool.py verify`, `provenance --source ragflow_p1` (11 files at `606afdaa5`).
2. Host pytest `test_canonical.py test_vendor.py`; lab-image `test_vendor` (in the sidecar suite).
3. forktest on `tests_required` minus the 11 that fail collection without services (RC-211's list): before (main
   checkout, minus the 2 new pin files; 162 files) vs after (worktree; 164). Expect after = before + the new pin cases
   (RC-209 6 + 4 RC-209 cells in `test_openai_stream_no_duplicate.py`, RC-232a 29) with an identical failure set.
4. Full sidecar lab-runtime suite (`run_sidecar_wt.sh`), compared with RC-211's per-module results.
5. pyright (lab config): worktree equal to RC-211's worktree run; main checkout 0/0 after the merge.
6. Review: sol (TIER regular) on this design + the diff.
7. Deploy: preflight (0 running ingestion tasks, idle `task` rows), merge, recreate api/ingestor/admin at once,
   in-container verify + manifest sha, retrieval smoke 3/3, RC-144 stub turns re-run (free), and one stub turn with
   `quote:false` on the grounded route if the stub reaches Stage-2 (else recorded as not observed), raw log scan.
