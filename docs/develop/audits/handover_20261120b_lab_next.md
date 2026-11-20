# Lab handover 2026-11-20 (b) → next lab session

Supersedes `handover_20261120_lab_next.md`. Read this file, then the top three ledger entries of
`docs/develop/go_migration_execution.md`. This session is the only writer of the production bug register.

## State

- Branch `spike/go-qdrant-rc1` (not pushed). Lab web `dist-8a3b1fb93` (rollback `dist-8c871ebcb`). No Go, sidecar or
  app-container change this session.
- Done this session:
  - W6 f2 U1, the browser pass: PASS (`audits/w6_f2_gap_20261120/u1_browser/`).
  - The enumeration's Grok review r2 (G9 answered).
  - U2, deployed (`u2_record.md`).
  - Register entries RC-209 (deployed in prod), RC-228 (lab fixed), and new RC-229, RC-230 and RC-231.
- `.claude/CLAUDE.md` (untracked, local) no longer imports `AGENTS.md`. It carries a binding digest, reviewed by Grok
  (`audits/w6_f2_gap_20261120/review_grok_claude_md_digest_r1.out`, fixes applied), plus a pointer to read the named
  `AGENTS.md` sections on demand. The operator approved this on 2026-11-20.
- Reviewer: **gpt-6.2-sol** (operator via the prod session, 2026-11-20; `feedback_review_policy.md`). It runs on the
  default account with the Codex app's newer binary, not `/usr/bin/codex` 0.165.0. Use
  `CODEX_BIN=$(ls -d ~/.codex/packages/app-server-daemon/releases/*/bin/codex | sort -V | tail -1)`, then
  `"$CODEX_BIN" exec -m gpt-6.2-sol -s read-only …`. Lab probe 2026-11-20: codex-cli 0.171.0, answer "ok".
  The lab's `.claude/agents/codex-code-reviewer.md` now does this for the regular tier (operator OK 2026-11-20,
  `64fa64005`, matching prod `a65546b96`; the file is gitignored, so it needs `git add -f`). A probe of the agent's
  command reached gpt-6.2-sol and left the tree untouched.
- Worktree `/home/jo/rf/ragflow_go-u2text` (branch `lab/w6f2-u2`, merged) can be removed. Its `web/node_modules` is a
  symlink to `deps-dd5208c0`.

## Next units, in order

1. **U3 corpus gaps page** (enumeration G3). Write the design first, then a complex-tier review.
   - Render the Go answer's `unprobed` bucket, the top-level `failed_queries` and the per-row `failed_queries`.
     Citations: `internal/forkeval/jobs/results.go:47, :64-65, :77-86, :122`.
   - Reuse `listSymbolMaps` and `use-symbol-maps.ts`.
   - Add the sidebar entry and the route only. The dataset evaluation page stays out.
   - A coverage run costs embedding calls only. Use a throwaway, or the TCM copy with an OK.
2. **G9 enrichment stamp.** The lab document list does not answer `artifact_enrichment_version`: the lab has no
   `DocumentListItem` field and no projection for it. The unit needs the Go list field and the web stamp.
3. **RC-209 lab port.** Vendor the `dialog_service.py` and `openai_api.py` hunks from fork `b3b6e1438` plus both pin
   files (`test_rc209_answer_tail.py`, the RC-209 cells of `test_openai_stream_no_duplicate.py`). Follow the vendor
   procedure (manifest, verify, forktest, sidecar suite, recreate api/ingestor/admin).
4. Register items open in the lab:
   - RC-229: `<source srcset>` scheme, Low.
   - RC-230: the stream rewrite residual. It needs a design and goes with prod.
   - RC-231: 58 zh labels plus `parserLabel.*`. Translating them needs zh text; ask whether prod translates first.

Deferred, unchanged: G4/G5 (Build now and the generate buttons; GraphRAG unit, D6), G7 (F20 pipelines), G6 tag table
(until tag-set admission). Later: per-field lexical indexing for upstream datasets; the text-to-SQL and GraphRAG units;
WP17 at the next upstream GA tag; RC-215. Mythos: nothing before 2026-11-21.
