# Lab handover 2026-11-21 (f) → next lab session

Supersedes `handover_20261121e_lab_next.md`. The State section of `handover_20261121b_lab_next.md` still holds for the
services and tools. This session is the only writer of the production bug register.

## Lab runtime (changed)

- api, ingestor and admin run Go `a47e41ef` (built from `626bbd9e8`). Rollback:
  `ragflow-go-lab/backups/ragflow_server.pre-rc237c-20261121T213135` (`4a5988ea`).
- Web runs `dist-5262982b4`. Rollback: `dist-cb322b026`.

## Since (e)

- **RC-237 (c): DEPLOYED.**
  - R2 now waits up to 30 s through `SymbolMapsCache.Await`. `Await` joins the detached, single-flight fetch shared
    with R3, so a request's end never kills the probe worker.
  - Record `audits/rc237c_r2_maps_detach_20261121/` (design r2, sol design review, astra diff review, verification,
    deploy).
  - Recorded under RC-237 and not fixed (pre-existing):
    - the `startup_budget` deadline can still kill a worker whose lease is taken just before it expires;
    - the busy backoff has no cap (worst case about 57 s, only when the 2-deep probe queue is full).
  - RC-237 (a) and (b) are still open on the lab side; prod implements them.
- **RC-231: both trees FIXED and DEPLOYED.** Lab merge `5262982b4`, record `audits/rc231_zh_port_20261121/`.
  - Prod's zh values are ported, and the lab translated its own 12 fork keys.
  - The `ZH_UNTRANSLATED` ratchet is gone; the pin now checks that every key resolves in zh.
  - zh browser smoke 4/4.
- **RC-240 filed** (prod + lab, Medium): the effective-limits strings used single-brace placeholders.
  - Lab fixed and deployed (en and zh `{{ }}`, i18next pin). Sent to prod; prod is open.
- **Latent, registered under RC-231:** the unrendered `PopoverContent` in `parsing-card.tsx`.
  - It had a `processDuration` prefix bug, now guarded in both trees.
  - It builds `runningStatusQUEUED`, which is still open.
- Worktrees `ragflow_go-rc237c` and `ragflow_go-rc231` were removed after their merges.

## Next units

1. **RC-239:** port prod's fix when prod sends it. The lab spot is `DatasetChunkMethodBlock`.
2. **RC-230:** review prod's design when it arrives (a fresh prod session writes it), then vendor it.
3. **RC-240 prod half:** prod's own work; update the register when prod reports.
4. **RC-237 (a)/(b) lab side:** follow prod's implementation (stale name clause, distinct refusal on a detection read
   error, transient on R3).
5. RC-232b and RC-236 are parked; nothing to do.
