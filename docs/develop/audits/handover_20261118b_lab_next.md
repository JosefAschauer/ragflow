# Lab handover 2026-11-18 (b) → next lab session

Read this file, then the top ledger entry of `docs/develop/go_migration_execution.md`. The standing rules are in
`.claude/CLAUDE.md`, `AGENTS.md` and the memory index. This session is the only writer of the production bug
register. This file supersedes `handover_20261118_lab_next.md`; its items 2 to 4 carry over unchanged below.

## State

- Branch `spike/go-qdrant-rc1`, head `7efff1aea`.
- **The lab web is served (W6 f1)** at `http://127.0.0.1:13000`:
  - `docker/compose.go-web.yml` and `docker/nginx/ragflow.go-lab.conf`; rebase prompt L69;
  - evidence in `audits/w6_f1_lab_web_20261118/`.
  - The bundle is `/home/jo/rf/ragflow-go-lab/web/dist-043e01aca`, reached through the symlink `current`.
  - RC-191 and RC-192 unit B are deployed. The RC-191 browser smoke passed.
- **Deploy and rollback of the web:** build into a new `dist-<commit>`, re-point `current`, then
  `docker compose -f docker/compose.go-web.yml up -d --force-recreate`. Editing the config also needs a recreate,
  because the single-file mounts keep the old inode.
- **Web build and Jest:**
  - Use the complete install `/home/jo/rf/ragflow-go-lab/web/deps-875ab8b8/node_modules`: link it as
    `web/node_modules` and remove the link afterwards.
  - The u7w install lacks peer dependencies (the host npm config sets `legacy-peer-deps=true`), so `vite build`
    fails on it.
- **UI login:** `tcm-copy@lab.invalid`, with the password in `/home/jo/rf/config_go/secrets/identity/tcm-copy-password`.
  A Playwright template is `audits/w6_f1_lab_web_20261118/smoke_rc191.py` (system Chrome; run with `python3`, not
  `-I`). Never point the web or a host `npm run dev` at host `:9380`/`:9381`; those ports are production's.

## Open from this session

- Unit B is not verified in a rendered chat answer: a live answer is a paid model call. Ask the operator before
  making one.
- The nginx resolver after an api recreate is unverified. Check it at the next api recreate: after the recreate,
  `/api/v1/system/version` through `:13000` must still answer.

## Next

1. **RC-206:** port ragflow_p1's `web/jest-esbuild-transformer.cjs`, which uses babel only for files with
   `jest.mock(`. Then try replacing unit A's `@/components/markdown-editor` mock in
   `parser-config-validation.test.ts` with a `mermaid` mock. The full Jest suite must stay green (217/217).
2. **Open register items**, each needing design and review:
   - RC-201 (inner LaTeX de-escape; keep a bare `\\` as a row break);
   - RC-203 (`htm`/`html` source-locate asymmetry; upstream);
   - RC-204 (Switch `useId` vs `FormLabel htmlFor`; upstream);
   - RC-207 (the allow-list keeps any className; prod and lab);
   - RC-208 (`data:` images in HighLightMarkdown).
   - RC-205 is the prod session's to decide.
3. **W6 f2** (fork dataset create/edit forms in the lab web) is now unblocked by f1. See plan_v2 §W6: 16–28 h, and
   two complex-tier reviews because it crosses the wire.
4. Later, unchanged: per-field lexical indexing for upstream datasets; the text-to-SQL and GraphRAG units; WP17 at
   the next upstream GA tag. Mythos: nothing before 2026-11-21.
