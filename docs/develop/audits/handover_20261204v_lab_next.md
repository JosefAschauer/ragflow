# Lab handover 2026-12-04 (v) → next lab session

Supersedes `handover_20261204u_lab_next.md`. Its open items carry forward, except the one settled below.

## Done since (u)
- **Chat model of the 7 DeepDOC chat documents** (commit `4603e26ce`, read-only probe
  `p_parsers_20261202/phase8_estimate/p8_chat_model_probe.py`, recorded in `ESTIMATE.md` and `output.txt`):
  - 5 resolve to mimo on OpenRouter (tenant default): `16384fe6`, `f9853a3a`, `fa0fb408`, `fb56af06`, `fa7dbe26`,
    all in dataset `cf42e596`.
  - 2 resolve to production VLLM `Qwen3-VL-8B-Instruct-FP8`, which the lab cannot reach: `2522c93e`, `4a23c242`.
  - Consequence: at most the 5 mimo documents can get a real TOC or extras before T3b; the 2 VLLM documents get
    none until P-DEPLOY's production-VLLM decision.

## Next (lab)
1. **Phase 8 paid run for the 30:** still blocked on the RC-389 re-vendor (waiting on RC-417).
   - Ordering call for the operator, with the paid-run OK (Q-E): run the 7 after T3b, or accept the double figure
     cost (mid $0.2, high $7.5). The probe above is the input to that call.
   - Recommend a dedicated key with a limit; read `usage` and `byok_usage` before and after.
2. **Reviews:** the next code or diff review goes to agy Neon, with sol in the same turn and a byte-identical brief.
3. **Register:** RC-442 fix recorded (prod `4a3dfbe46`, not live until the executors restart, operator OK; the
   next re-vendor takes `RedisDB.connection_params()`). RC-454 registered (D). Both acked to prod.
   RC-443 plan r2 (prod `4e4bdce99`): its "new candidate" is RC-141 (updated; the re-vendor that takes the fix
   must drop the `test_vendor.py` `CLOSURE_RESIDUE` line); leads registered as RC-455 to RC-457 (D). Acked
   (register `a8555371c`). RC-443 r3 (`ff1da2bed`) lead → RC-458 (C, provisional): `index_exist` turns store
   errors into False. The lab reaches it on the answer path's doc-meta reads S27/S28 through the gateway. Go
   residual: `skill_indexer.go:465` (C, Low). Acked (`91c70a9d4`, `a1baf9fa7`).
4. **Still waiting:** the re-vendor (RC-417); the operator's decisions on the P-PARSERS
   text-layer unit, the RC-430/432 unit, the oracle user and the migrator question.

Facts: as in (t). Foreign change: the 4-line `AGENTS.md` change from another session, never staged.
