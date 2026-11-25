# Lab handover 2026-11-25 (a) → next lab session

Supersedes `handover_20261124a_lab_next.md`. Runtime: api, ingestor and admin run Go `b2e3405f` (RC-251) with the
sidecar tree of merge `088ac73e3` (manifest `38395c1b1a056465`). The web runs `dist-554587c6a` (unchanged). This
session is the only writer of the production bug register.

## Since (2026-11-24 a)

- **RC-258 fork route change vendored** and **RC-251 vendored + Go refusal moved**, one deploy 2026-11-25 12:40:45Z
  (merge `088ac73e3`; record `audits/rc251_rc258_vendor_20261125/README.md`; register RC-251 lab DEPLOYED, RC-258
  lab vendor DONE). `chat_api.py` stays at base on purpose (reason in the record and register). Go now serves a body
  `reasoning: "0"` (the fork's `reasoning_enabled`). Previous binary backed up as
  `ragflow-go-lab/backups/ragflow_server.pre-rc251-20261125T124036` (`a5bff5a5`). Rollback order: binary first, then
  revert the merge (a new binary with the old sidecar would run `DeepResearcher` on a served body `"0"`).
- sol r1 SHIP WITH CHANGES (F1 record, F2 six pins), applied.
- Worktree `/home/jo/rf/ragflow_go-rc251` (branch merged) can be removed.

## Next units

1. **RC-247:** port prod's design; cover Go's ingest path (`forkrun` `PlanConfigs`) and the profile fallback.
2. **RC-249:** port prod's `run-stream.ts` fix (lab `:97`) with its pin and a lab web build.
3. **RC-259..265 lab reach reads** (one short read per entry; RC-259's Quart parts do not apply), and RC-252..257 when
   prod schedules them.
4. R-10 (RC-237 residual) if prod takes it up; RC-232b and RC-236 stay parked.

## Notes (carried and new)

- The `api.apps` pin files of a vendor's `tests_required` cannot collect in the lab harness, with or without
  `--lab-services` (RC-142, `NameError: manager` at `evaluation_api.py:25`); run them one by one only to record that,
  since together they also break each other's collection.
- Live reasoning probe: `audits/rc251_rc258_vendor_20261125/deploy/rc251_probe.py` (toggle chat `966f337e`'s
  `prompt_config.reasoning` in the lab MySQL around phase `on`, restore to `false`).
- The next vendor of `dataset_api_service.py`: see handover (e) of 2026-11-22, "Notes for the next vendor".
- 31 `artifact_enrichment` rows at progress -1 in TCM KB `415b04a6…` are by design ("lane: capped"); raising
  `enrichment_vlm_call_cap` starts paid VLM calls and needs the operator's OK (D6).
- A Go build from a worktree: the offline builder with the `go-lab-test.sh` mount set, root `build-u2adm`, output
  `bin-<topic>`, `bash build.sh --go` (this unit's `deploy/build.txt`). A worktree needs `mkdir -p .cache
  internal/binding/cpp/cmake-build-release; touch deps/cl100k_base.tiktoken` before `docker/go-lab-test.sh`.
- forktest from a worktree needs `LAB_RUNTIME=/home/jo/rf/ragflow_go/.runtime/vision`.
- The sidecar lab-runtime suite takes about 50 minutes (41 modules); do not wrap `run_sidecar_wt.sh` in a 2400 s
  timeout.
