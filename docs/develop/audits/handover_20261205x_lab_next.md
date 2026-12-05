# Lab handover 2026-12-05 (x) → next lab session

Supersedes `handover_20261205w_lab_next.md`. Its open items carry forward unless settled below.

## Settled this session (lead decisions with the advisor; operator rule: decide, don't ask)
- **RC-417:** the lab asked prod to take it next, and prod accepted. Prod order: RC-464 Unit 1 (strict probe, inv 315),
  then RC-417 (source commit + `rc408_wraps.pdf` pin; U6 does not gate it), then RC-472 (its own unit after sol r1
  rejected folding it into RC-464), then one restart request. Register `4aa8adbf5`, `4100d0f76`.
- **RC-458 / RC-464 option (a):** the operator chose it (relayed by prod). Only the `:1614` probe inside
  `QdrantConnection.search` becomes strict; `index_exist` is unchanged, so RC-458's S27 skip stays (lab C). Recorded.
- **P-PARSERS Go text-layer unit (RC-418/424/428):** not started. They stay C with their recorded triggers, and the lab
  must not fire its own trigger (fix-by-class rule, operator 12-01). No longer an operator item.
- **RC-430 / RC-432:** no unit. RC-430's residual stays C: prod has 1,276 disabled documents and none holds chunks
  (read-only probe, `audits/rc429_430_reach_20261204/rc430_doc_status_probe*`), and prod's toggle
  (`document_api.py:2170`, `:2259`) has the same unlocked window. RC-432 stays C; trigger: any package that changes
  `deleteDataset`. Register `7bf9a528e`, `4100d0f76`.
- **Oracle user `t1-oracle@lab.invalid`:** stays (handover (s)); only the admin login would be an operator line. Not
  an open decision.
- **Migrator question:** registered as **RC-475** (D, Low; register `9a94d9a97`), relayed, and prod acked it
  (queued at low priority after RC-472). Next free number: **RC-476**.

## Next (lab)
1. **Re-vendor enumeration (next unit, critical path; none exists yet).** Draft it now against prod HEAD; only the
   RC-464 Unit 1 and RC-417 commits are still missing. Contents:
   - the file delta from the vendored base (fork `9b5b74784` per RC-417; check the manifest) to prod HEAD, crossed
     with the lab-changed vendored files (`pdf_parser.py`: RC-128/285/329/344/408, and the rest);
   - the carries per RC: the RC-443 notes (CLOSURE_RESIDUE line, `raise_errors`, three digests), RC-442's
     `RedisDB.connection_params()`, RC-460/461/462/469, RC-389, RC-410, RC-433, the strict probe (inv 315), plus the
     digests, goldens and pins that move;
   - the index-mode vendored `search` callers (option (a) turns this into a precondition): which collections they
     name, and what the index gateway answers for a missing or unadmitted one. A clean False changes nothing; a
     refusal or 5xx raises after the re-vendor;
   - RC-417's vision reach (`_render_vision_units` path), marked "not traced" in its entry.
   The enumeration is its own deliverable, reviewed (sol) before any code. Spot-check any explorer output.
2. **Phase 8 paid run** after the re-vendor: still needs the operator's own OK (Q-E). T3b stays gated by L1 (the
   go-live chat endpoint list and P-DEPLOY's production-VLLM decision, the operator's).
3. **Reviews:** the next code or diff review goes to agy Neon, with sol in the same turn and a byte-identical brief
   (re-read `reference_agy_neon_headless_review.md` first).

Facts: as in (t). Note: one `sed -i` line edit touched the register this session (a line-number fix, verified);
use Edit only on shared files. Foreign change: the 4-line `AGENTS.md` change from another session, never staged.
