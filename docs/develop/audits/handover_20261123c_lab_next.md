# Lab handover 2026-11-23 (c) → next lab session

Supersedes `handover_20261123b_lab_next.md`. Runtime: api, ingestor and admin run Go `fd2165c3` (RC-250) with the
sidecar tree of merge `8df2853fd` (RC-243; manifest `20d43384424e7ca4`). The web runs `dist-554587c6a` (unchanged).
This session is the only writer of the production bug register.

## Since (b)

- **RC-243 vendored and deployed in the lab** (merge `8df2853fd`, recreate 15:55Z; record
  `audits/rc243_vendor_20261123/README.md`). Fork `c3b07bc96` (invariant 258): per-chunk / per-round
  `report_liveness` inside non-stream calls. Vendored `chat_model.py` + `test_rc243_guarded_liveness.py`; the three
  comment-only files not vendored (`chat_api.py` at `c3b07bc96` also carries `c4ac83413`, held at base). sol r1 SHIP.
  Gaps: the 10 pins cannot collect in the lab harness (`api.apps`, RC-142 class); no live paced-stream turn. Prod is
  not live yet (restart pending operator OK).
- **RC-252 to RC-258 filed** (register `a176a16a3`; prod's R1–R7 from its RC-243 review; silent units under the
  liveness reporter). Lab reach by code read: RC-254 (TTS) not reached (Go refuses `prompt_config.tts`); RC-255
  (`expand_vision_hits`), RC-256 (`GptV4` retry, lab grounding via `OpenRouterCV`) and RC-258 (client `tools` /
  `toolcall_session` forwarded in the raw body, `chat_fork.go:239`) reach; RC-252, RC-253, RC-257 only with a model or
  tools the lab does not configure. Prod has the numbers; RC-258 needs a contract decision (strip or refuse the keys).
- Worktree `/home/jo/rf/ragflow_go-rc243` and branch `lab/rc243-vendor`: remove after this handover is committed.

## Next units (all wait on prod)

1. **RC-244:** prod's next unit. Vendor when prod reports it (RC-243's record is the latest pure-vendor template).
2. **RC-251:** decided contract (`rag_agent`'s rule). When the fork commit lands: vendor it, and in the same deploy
   make Go serve a body `reasoning: "0"` (`chat_fork.go:371-375`, pin `chat_fork_test.go:549` flips to served). Never
   deploy the Go change before the vendor.
3. **RC-247:** port prod's design; cover Go's ingest path (`forkrun` `PlanConfigs`) and the profile fallback for
   documents without a `fork_document_config` row (prod confirmed its design covers both).
4. **RC-249:** port prod's `run-stream.ts` fix (lab `:97`) with its pin and a lab web build. RC-248: no lab reach.
5. **RC-258:** operator decided 2026-11-23: **refuse** a chat body carrying `tools` or `toolcall_session`. Lab unit
   (independent of prod): Go refuses both keys by name in `forkRefusals` (`chat_fork.go`), with a pin; vendor prod's
   route change when it lands. **RC-252..257:** wait on prod's scheduling.
6. **R-10 (RC-237 residual):** follow prod's design if prod takes it up. RC-232b and RC-236 stay parked.

## Notes (carried)

- The next vendor of `dataset_api_service.py`: see handover (e) of 2026-11-22, "Notes for the next vendor".
- 31 `artifact_enrichment` rows at progress -1 in TCM KB `415b04a6…` are by design ("lane: capped"); raising
  `enrichment_vlm_call_cap` starts paid VLM calls and needs the operator's OK (D6).
- A Go build from a worktree: offline builder, root `build-u2adm`, a separate output dir (`bin-<topic>`); mount the
  real `build-u2adm/deps/cl100k_base.tiktoken` over the worktree's empty `deps/cl100k_base.tiktoken`
  (RC-250 `deploy/build.txt`).
- forktest from a worktree needs `LAB_RUNTIME=/home/jo/rf/ragflow_go/.runtime/vision`.
