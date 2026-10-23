# Handover S3: W2c landed; next W2d Go seam and W4 streaming (written 2026-10-23)

Read first: the repository `CLAUDE.md`/`AGENTS.md` and the MEMORY index (especially "Go-lab W2c merged", "Go-lab R1
deployed", "rc2 build.sh wipes native cache"). Then this file. Then `plan_v2.md` W2d, W3 (stream-path save) and W4;
`w0_design_v3.md` §4-§5 and §9; `vision_sidecar/ANSWER.md`; `w2c_audit.md` §5 and §7.

## State at handover (main checkout `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1`, all local, unpushed)

- **W2c merged, not deployed:** `1aaa63116` (implementation `51a664698` on `lab/w2c`), docs `53c28ec14`. The
  forkquery gateway serves the answer path's doc-meta reads on `ragflow_doc_meta_<tenant>` for every delegation
  tenant: S26 by id, S27 per-dataset scroll, S28 by ids of one dataset. S28 is new beyond W0; reference-metadata
  enrichment reaches it, and a chat request alone can switch that on. All three are dataset-scoped only, with no
  document check. `/exists` is relayed. Every other doc-meta route is refused, including the create on a missing
  collection (D3; register RC-27). Real-client bodies are recorded in `w2c/recorded_doc_meta.json` (lab image,
  `--network none`); reviews are `review_w2c_audit_r1.md` and `review_w2c_impl_r1.md` (SHIP).
- **Why not deployed:** query mode reaches no doc-meta reader (the Go route refuses meta filters and enrichment), so
  the running binary would behave the same. The new binary ships with W2d.
- **Binary in the lab:** still the R1 build (`/home/jo/rf/ragflow-go-lab/build/bin/ragflow_server`).
- Tests: `GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-rc2 bash docker/go-lab-test.sh ./internal/forkquery/...`
  passes on main. A new worktree needs the empty mountpoints `.cache/` and `internal/binding/cpp/cmake-build-release/`
  and the empty file `ragflow_deps/cl100k_base.tiktoken` before `go-lab-test.sh`, plus `LAB_RUNTIME_VISION=
  /home/jo/rf/ragflow_go/.runtime/vision`.

## Next steps, in order (plan_v2 S3)

1. **W2d, the Go seam:** the answer pool (multi-frame stream reader), the fork branch in `AsyncChat` replacing the
   `fork_profile_chat` refusal, refusals moved to the callers W0 keeps refused, `cmd/fork_answer.go` on `build.sh`'s
   list, config `fork_sidecar.answer.*`, L30 text and the six `ErrForkChat` tests. Route: impact analysis → design
   → codex review (complex) → implement → review (cap 2). Fable is allowed for planner and implementer (operator,
   2026-10-23); reviews stay on the codex tiers.
2. **W4 streaming together with W3's stream-path save** (one stream-loop rewrite, plan_v2 S3).
3. End S3 with `handover_s4_citations.md`.

## W2d inputs from W2c (must be decided in the W2d design)

- **`Delegation.Documents` for answer mode** (`w2c_audit.md` §5, review r1 F1). The fork's chat scope can be wider
  than the request's `doc_ids`: the meta filter adds its matches to the base ids, the follow-up `hard_doc_ids`
  fallback can reach outside the scope, and pinned prior chunks come along. The chunk-content shapes (S16-S25)
  refuse documents outside `Documents`. Define it to cover those paths, or leave it nil.
- **Chain race (impl review N2):** `restartChain` lets a second identical first page cancel a concurrent run's
  pending offset. Check whether answer mode can run two identical S27 scrolls at once under one token.
- **S33 end to end** (a music turn through `_detect_symbol_domains` → S27) is W2d's acceptance pin; W2c proved the
  gateway half only.
- The answer worker reads doc-meta through `settings.docStoreConn` (`canonical_answer.py:294-300`); W2d registers
  the delegation it reads under.

## Open items

- R1's recorded gap: no worker-side pin for an `error`/`boundary` frame carrying records (`w2b_design.md` §12 item 3).
- D14 open items are unchanged (`handover_s2f_r1.md`, "Open items from D14").
- Production re-vendor workstream (`handover_s2g_w2c.md`): still waiting for production's invariant-193 round to
  be committed and deployed. W2d does not depend on it.
- Removable merged worktrees: `/home/jo/rf/ragflow_go-w2c`, `/home/jo/rf/ragflow_go-r1`, plus the list in
  `handover_s2f_r1.md`.
