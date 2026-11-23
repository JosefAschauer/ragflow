# Lab handover 2026-11-23 (b) → next lab session

Supersedes `handover_20261123a_lab_next.md`. Runtime: api, ingestor and admin run Go `fd2165c3` (RC-250) with the
sidecar tree of merge `7af71ad69` (manifest `a936171684021883`, unchanged by RC-250). The web runs `dist-554587c6a`
(unchanged). This session is the only writer of the production bug register.

## Since (a)

- Register: RC-242 deployed in prod (operator-approved `ragflow_test` restart 11:05:18Z, prod record `8c554c173`;
  lab `00596e935`).
- **RC-250 fixed and deployed in the lab** (merge `7af71ad69`; record `audits/rc250_dialog_snapshot_20261123/`:
  `enum.md`, `design.md`, `README.md`).
  - Go's refusal read returns the text of `prompt_config`, `llm_setting`, `meta_data_filter` and `kb_ids` from the
    same SELECT; the answer frame carries them as `dialog_columns`; the sidecar applies them to the dialog it loads.
    Go and the sidecar changed the frame key set together (deploy them together on any rollback).
  - Reviews: enumeration sol r1, design sol r1 (both APPROVE WITH CHANGES, applied), code astra r1 SHIP WITH CHANGES
    (F1: the gate-8 recorder `s3b/record_answer_shapes.py` now sends `dialog_columns`, as does `w2a_step0.py`).
  - Deploy: binary backup `ragflow-go-lab/backups/ragflow_server.pre-rc250-20261123T120551` (`11955eef`); stub
    stream and non-stream turns `final`; retrieval smoke 3/3; logs clean. Rebase prompt L80.
  - Worktree `/home/jo/rf/ragflow_go-rc250` and branch `lab/rc250-dialog-snapshot` removed after the merge.
- **RC-251 filed** (fork + lab, Low): the fork's two reasoning predicates disagree (`rag_agent` vs `async_chat`), so a
  body `reasoning: false` does not turn off a dialog's reasoning; Go's refusal mirrors `rag_agent`'s rule, so the lab
  serves such turns with reasoning on. Reported to prod; the fix waits on prod's contract decision.

## Next units (all wait on prod)

1. **RC-243, then RC-244:** prod's queue (prod confirmed the order 2026-11-23). Vendor each fix when prod reports it;
   the RC-241 record is the template for a pure-vendor port.
2. **RC-251:** the operator decided the contract (prod message 2026-11-23): `rag_agent`'s rule is the single predicate
   (body `reasoning` key wins when present, else the dialog's; falsy or `"0"` is off). Prod's fix (one shared helper
   at `:5427`, `:1565`, `:1897`) is queued after RC-244. Lab unit, when the fork commit lands: vendor it, and in the
   same deploy make Go serve a body `reasoning: "0"` (today refused, `chat_fork.go:371-375`, pin
   `chat_fork_test.go:549` flips to served). Never deploy the Go change before the vendor (register RC-251).
3. **RC-246 to RC-249** (operator decisions 2026-11-23, prod handover `382cda776`; prod order RC-243, RC-244, RC-251,
   RC-247, then RC-249 and RC-248):
   - RC-246: closed as intended behaviour; nothing to do.
   - RC-247: port prod's design (ingest overlays the six vision keys from the dataset; a query asks only for vectors
     the document has). The port must cover Go's ingest path (`forkrun` `PlanConfigs`) and the profile fallback for
     documents without a `fork_document_config` row.
   - RC-249: port prod's `run-stream.ts` fix (lab `:97`) with its pin and a lab web build.
   - RC-248: test-only in prod; no lab reach (the lab does not carry the test file).
4. **R-10 (RC-237 residual):** follow prod's design if prod takes it up.
5. RC-232b and RC-236 stay parked.

## Notes (carried)

- The next vendor of `dataset_api_service.py`: see handover (e) of 2026-11-22, "Notes for the next vendor".
- 31 `artifact_enrichment` rows at progress -1 in TCM KB `415b04a6…` are by design ("lane: capped"); raising
  `enrichment_vlm_call_cap` starts paid VLM calls and needs the operator's OK (D6).
- A Go build from a worktree: offline builder, root `build-u2adm`, a separate output dir (`bin-<topic>`); mount the
  real `build-u2adm/deps/cl100k_base.tiktoken` over the worktree's empty `deps/cl100k_base.tiktoken`
  (RC-250 `deploy/build.txt`).
