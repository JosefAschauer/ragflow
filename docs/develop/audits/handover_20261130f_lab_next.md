# Lab handover 2026-11-30 (f) → next lab session

Supersedes `handover_20261130e_lab_next.md`. Runtime unchanged: api, ingestor and admin run Go `27e0bc2b`; web
`dist-da41bb363`; chat stub unchanged. This session is the only writer of the production bug register.

## Since (2026-11-30 e)

- RC-350 residual closed at runtime (`audits/rc350_agentic_20261130/README.md`, commits `abf5aa229`, `5e87d2d9c`).
  - Agentic stub turns ran in the reasoning-channel and inline cells, 28/28 PASS each. Every turn was proven by its
    `agentic turn done` log line.
  - Native stream final and OpenAI stream `final_content` are in the fork form. The stored content equals the final.
    Non-stream returns the body only.
  - These are runtime observations: M6b and M8f are still not killed by an automated pin. Their definitions were never
    recorded.
  - Not covered: an agentic final with citations (the stub makes no tool call).
- Registered RC-374 (lab Go, Low, observation only): the agentic final repeats the answer inside its think block, and
  a raw inline think in the final is folded into the thought. Cause: `agentic_rag/agent.go:682` and `:628`, and
  `agenticFinalAnswer`.

## Next (lab)

1. RC-267 step 4. Scope checked this session; it is a full port, not "vendor and bind two rows".
   - Golden v2 sha256 verified against ragflow_p1 `108911185` (`afdcd4ef…a6249a`). It is not vendored yet.
   - Prod `vision_index_name(tenant_id, kb_id=None, *, generation=None)` is at `rag/utils/vision_rag.py:129` @
     `108911185`. The vendored copy (`vision_sidecar/vendor/rag/utils/vision_rag.py:114`) has no generation.
   - No `vision_generation` exists anywhere in the lab, neither in Go `internal/entity` nor in the sidecar models. Prod
     added `knowledgebase.vision_generation` and `task.vision_generation`.
   - Go has no name helper. The name is concatenated at `forkrun/runner.go:837`, `forkrun/enrich.go:198`,
     `forkindex/visiongateway.go:57`, `forkindex/enrichment.go:170`, `forkindex/visualgraph.go:187`,
     `forkquery/registry.go:243,247` and `forkquery/labdata/selection.go:27`, plus `qdrant.VisionCollectionNames`
     (`service/dataset/fork_vision_settings.go:369`). The `_vision` suffix tests are in `engine/qdrant/storage.go` and
     `connector.go`.
   - First step: an enumeration deliverable, reviewed before any code. It covers every Go and sidecar
     writer/reader of a vision collection name, the prod step-4 diff (`781ac44d0`) hunk list against the vendored
     bytes, the shared-schema columns on both sides, and RC-357 W1-W9 and RC-358 lab reach. Then design, then
     implementation, on the plan→review route.
2. RC-370 needs an operator decision before any code.
3. RC-372 first bullet (an error final after partial deltas stores nothing), if picked up.
4. RC-353 residuals (RC-368, RC-365, RC-362), RC-371 and RC-369 with prod, if the operator wants it.
5. RC-374 only if the agentic think-block form matters to the operator.
6. Items 2-6 of `handover_20261129b_lab_next.md` "Next" carry over unchanged.

Waiting on others: unchanged from `handover_20261130d_lab_next.md` (operator calls on RC-359, RC-370 and the RC-352 r2
fix `bcef4f2b6`).

## Notes

- Agentic stub recipe: `audits/rc350_agentic_20261130/probe.py <out> {channel|think}`. It selects the agentic route
  through `prompt_config.reasoning` 5 on a throwaway chat. Stub transcripts are at
  `.runtime/chat-stub/transcripts/<run>.*`.
- Worktrees `/home/jo/rf/ragflow_go-rc353`, `-rc352`, `-rc356` and `-rc350` are merged and can be removed (operator).
- Carried notes of handovers 2026-11-30 c/b/d/e and 2026-11-29 b still apply.
