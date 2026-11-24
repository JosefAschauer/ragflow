# Lab handover 2026-11-24 (a) → next lab session

Supersedes `handover_20261123c_lab_next.md`. Runtime: api, ingestor and admin run Go `a5bff5a5` (RC-258) with the
sidecar tree of merge `0d854a3c9` (RC-244; manifest `b0867dacaea346b0`). The web runs `dist-554587c6a` (unchanged).
This session is the only writer of the production bug register.

## Since (c)

- **RC-244 vendored and deployed in the lab** (merge `0d854a3c9`, recreate 09:02Z; record
  `audits/rc244_vendor_20261124/README.md`). Fork `395392803` (invariant 259): a cancelled `thread_pool_exec` drains
  its worker with the loop running; `cancel_and_wait` at S1 (graphrag lease) and S2 (`rag_agent` stream finally, not on
  the lab path: the lab calls `rag_agent` with `stream=False`). Six files fork-equal; sol r1 SHIP. Prod deployed it
  08:03:49Z (prod `08abd154f`); severity Medium (operator ruling 2026-11-24).
- **RC-258 fixed and deployed in the lab** (merge `a91d58cd0`, binary `a5bff5a5`, recreate 09:06Z; record
  `audits/rc258_client_tools_20261124/README.md`). Go refusal `client_tools`: a body carrying `tools` or
  `toolcall_session` (any value) is refused before any write. sol r1 SHIP WITH CHANGES (applied). Previous binary
  backed up as `ragflow-go-lab/backups/ragflow_server.pre-rc258-20261124T090624` (`fd2165c3`).
- **Register:** RC-244 ruling and deploys; RC-259 to RC-265 filed (prod's RC-244 work and code review; lab reach not
  read yet).
- **Readiness re-check** (`readiness_20261107/recheck_20261123.md`, `443657b7e`): needed / issues / after go-live, about
  65-75 agent-days plus about 20 if chunk editing is in scope; four operator decisions listed there.

## Next units

1. **RC-258 fork route change:** fork `41ef6466e` (invariant 260), live in prod since 2026-11-24 14:00:27Z. Vendor
   set and the `chat_api.py` caveat (the file carries `c4ac83413`, held at base in the lab) are in the register's
   RC-258 entry. Check the sidecar route-copy drift test (`RouteCopyDriftTests`). Do not refuse on the lab's
   OpenAI-compatible route on RC-258's account (operator 2026-11-24 via prod: not refused; see register). The lab's
   Go refusal stays.
2. **RC-251:** fork `8985087cc` (invariant 261; prod deployed 2026-11-24 21:30Z; only `dialog_service.py` plus
   `test_rc251_reasoning_predicate.py`). Vendor it and in the same deploy make Go serve a body `reasoning: "0"`
   (`chat_fork.go:371-375`, pin `chat_fork_test.go:549` flips to served). Never deploy the Go change before the vendor.
3. **RC-247:** port prod's design; cover Go's ingest path (`forkrun` `PlanConfigs`) and the profile fallback.
4. **RC-249:** port prod's `run-stream.ts` fix (lab `:97`) with its pin and a lab web build.
5. **RC-259..265 lab reach reads** (one short read per entry; RC-259's Quart parts do not apply), and RC-252..257 when
   prod schedules them.
6. R-10 (RC-237 residual) if prod takes it up; RC-232b and RC-236 stay parked.

## Notes (carried)

- The next vendor of `dataset_api_service.py`: see handover (e) of 2026-11-22, "Notes for the next vendor".
- 31 `artifact_enrichment` rows at progress -1 in TCM KB `415b04a6…` are by design ("lane: capped"); raising
  `enrichment_vlm_call_cap` starts paid VLM calls and needs the operator's OK (D6).
- A Go build from a worktree: offline builder, root `build-u2adm`, output `bin-<topic>` (full command in the RC-258
  session; RC-250 `deploy/build.txt` shows the build log). A worktree needs `mkdir -p .cache
  internal/binding/cpp/cmake-build-release; touch deps/cl100k_base.tiktoken` before `docker/go-lab-test.sh`.
- forktest from a worktree needs `LAB_RUNTIME=/home/jo/rf/ragflow_go/.runtime/vision`.
- The sidecar lab-runtime suite takes about 50 minutes (41 modules); do not wrap `run_sidecar_wt.sh` in a 2400 s
  timeout.
