# Handover 2026-12-10za (lab session): U9 enumeration closed; U9 design next

This handover supersedes 10z. Every item in 10l's "Carried (binding)" section still holds, and so do 10t's open
caveats. The next free register number is **RC-646**.

## State

- **Main checkout:** `spike/go-qdrant-rc1`; the tip is this file's commit.
  - `.serena/project.yml` md5 is `26876eb1f0c84ef9a0595b7e492d5eee`.
  - `AGENTS.md` belongs to the operator: leave it unstaged.
- **Lab app:** unchanged since 10z (U8 binary `3f0e187c…`, web `dist-02c6047b6`).
- **10z items not repeated here** still apply: the web bundle deploy recipe, the rollback pair, and the U8 worktree.

## Done this session (U9, PLAN D7)

- **Advisor ruling: keep** pipeline preview, which is the D7 default; no operator exclusion exists. The restore follows
  PLAN §1 "How kept capabilities are carried":
  - upstream `stub.go` files and `web/src/ee-stub/` stay byte-identical;
  - the `fc356f03d^` bodies go into lab-named untagged files;
  - each seam call site makes a one-line call into the lab function (the U8 precedent, `inputs/u8/design_u8.md` §5).
- **Enumeration amended:** `inputs/u9/enum_facts.md` §0a (C8-C12) and §0b (C6 sidecar reach closed: no vendored
  preview code is reachable by call, so U9 is Go and web only; trace in `inputs/u9/c6_reach.md`).
- **Enumeration reviewed** by sol r1 (`review_u9enum_sol_r1.md`): APPROVE WITH CHANGES. All 10 findings are accepted
  and recorded in §0c. Lead verified F1, F8 and F9 against git; §0c supersedes the table rows it names.

## Next, in order

1. **U9 design** (`inputs/u9/design_u9.md`), then a sol design review, then an implementer in its own worktree
   `/home/jo/rf/ragflow_go-u9`. Run `codegraph init` on the worktree before briefing anyone. The design must settle:
   - **F8, web entry.** CE's web has hidden the pipeline Run button since `15390e731f` (in the lab's pre-merge tree
     too), and production shows it. Keeping preview with no way into it is hollow. The proposal is to show it as
     production does, with a lab call-site divergence in `pages/agent/index.tsx`; the ee-stub flag stays `false`.
     Take this to the advisor if unsure.
   - **C10, the `RunAgent` gates** (`service/agent.go:1801`, `:2067`). Check whether an orchestrator run of a
     dataflow canvas or of ingestion components worked at `fc356f03d^`. Keep the gates unless it did, and pin them
     either way: no test pins them today (F6).
   - **C11, built-in pipeline preview.** Leave it on the stub and add a deferred-refusal row, since CE never had it.
   - **C12, the three gate sites.** Two answer HTTP 403, but `bot.go:197` answers HTTP 200 with `CodeForbidden`, so
     it needs its own pin.
   - **F1, the binary pass-through.** Restoring `FileComponent`'s `binary` pass-through feeds the live
     `readParserBinary` (`parser.go:642-660`). Pin that path.
   - **F7.** A failed run's response carries no `message_id`; keep it like production or fix it, and say which.
   - **The first implementer check, with a named failure state:** whether `detectFormat`/`BuildDebugResultDSL`
     still fit the chunk shape after `551ef9272a`.
   - **C4.** Restore `TestParseAgentLogs`, `TestPersistAgentToolInvocations_*` and
     `TestWarnUnknownComponentParams*`; they cover ordinary agent code.
   - **Units by seam package:** task executor plus log sink, components (file, tokenizer, chunker, wiki), handler,
     web. Each gets its own pins and mutants. `component/empty_scope_stub_test.go` changes with the
     `shouldHaveEmbedding` reroute; the wiki one calls the stub directly and stays.
   - **Source:** take the code from `fc356f03d^` only. Production's Go debug files are a different revision (C5).
2. **Operator items still open:** the corner gold set (C4 in 10l) and the E24 write-path design.
3. **Register:** RC-639, RC-640, RC-644 and RC-645 are C with no fix unit; RC-641 (`_store_get` callers) still needs
   a call-path trace.
