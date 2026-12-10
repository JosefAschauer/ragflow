# Handover 2026-12-10z (lab session): U8 deployed (DONE); U9 next

This handover supersedes 10y. Every item in 10l's "Carried (binding)" section still holds, and so do 10t's open
caveats. The next free register number is **RC-646**.

- **Main checkout:** `spike/go-qdrant-rc1`; the tip is this file's commit.
  - U8 DONE records: `c9068b5993` (ledger checkpoint "WP17 U8 DONE", PLAN U8 row, `inputs/u8/browser_timeline.py`,
    `res/deploy_probes.txt`, `res/browser/`), plus the follow-up in this commit (`res/probes_post.txt`, the raw log
    re-scan line).
  - `.serena/project.yml` md5 is `26876eb1f0c84ef9a0595b7e492d5eee` (unchanged).
- **`AGENTS.md`** is modified and belongs to the operator. Leave it unstaged.
- **Lab app:** binary `3f0e187c…` (U8, built from `02c6047b6d`) in api, ingestor and admin, with 0 restarts. Web
  `current` → `dist-02c6047b6`.
  - Rollback pair: `ragflow-go-lab/backups/ragflow_server.pre-u8-20261210T230909Z` (`ac3469b5`) and
    `dist-a21c3efdb`.
- **U8 worktree** `/home/jo/rf/ragflow_go-u8`: the `web/node_modules` symlink is removed and the worktree is kept. Its
  untracked `.serena/` and `.codegraph/` must never be staged.

## Done this session

- **U8 deploy** (no `--migrate`; the diff does not touch `internal/agent/templates`):
  - Preflight: 0 active `ingestion_task`.
  - The binary is reproducible (sha256 `3f0e187c…` = the U8 build evidence). LLD 20.1.8; help works for `--api`,
    `--ingestor`, `--admin`, `--migrate` and `--syncer`.
  - Web: the served `index.html` equals the bundle's.
- **Probes**, all in `inputs/u8/res/deploy_probes.txt`:
  - API: `post-u8` matches the design, and the pre-deploy control equals `probes_pre.txt`.
  - Browser: the Timeline tab shows with its "No timeline yet" empty state, and the template select lists Timeline. 0
    console errors.
  - Retrieval: 30/30/30 chunks.
  - Log scan: 0 hits, re-confirmed on raw (`rtk proxy`) logs.
  - **UNVERIFIED:** a runtime timeline compile and the rendered X6 view (RC-644).

## Web bundle deploy recipe (in no doc before this; mined from the U7 transcript)

```
T=<tip sha>; W=/home/jo/rf/ragflow-go-lab/build-wp17/<unit>-work/web; NM=/home/jo/rf/ragflow-go-lab/web/deps-e0aeecf4/node_modules
rm -rf $W; mkdir -p $W/src; git -C /home/jo/rf/ragflow_go archive $T web internal docs | tar -x -C $W/src
ln -s $NM $W/src/web/node_modules; cd $W/src/web && timeout 1800 npx vite build --mode production > $W/vite.log 2>&1
cp -a $W/src/web/dist /home/jo/rf/ragflow-go-lab/web/dist-<sha9>
L=/home/jo/rf/ragflow-go-lab/web; ln -sfn dist-<sha9> $L/current.new && mv -T $L/current.new $L/current
docker compose -f docker/compose.go-web.yml up -d --force-recreate web
curl -s http://127.0.0.1:13000/ | md5sum   # must equal md5 of $L/dist-<sha9>/index.html
```

Before moving `current`, compare the top-level listing and `conf.json` with the previous dist. The memory
`reference_lab_go_binary_deploy` still covers only the binary half. Adding this recipe to it is open; if you add it,
use Edit and announce the change to the prod session.

## Next, in order

1. **U9** (pipeline preview, D7). The pre-check from 10y holds: every Go preview symbol is a `!ee` stub, and the web
   `PipelinePreview*` imports resolve to `src/ee-stub`, so "keep the new design" has no restore source.
   - The choice: restore the old dataflow debug path (`fc356f03d^`, which prod has) behind the new
     `RunAgent`/`IsIngestionCanvas` rejections, or record a deferred refusal (PLAN D7 marks preview OP-able).
   - Take this to the advisor first.
   - Then the enumeration review of `inputs/u9/enum_facts.md` (not yet reviewed), then the design.
2. **Operator items still open:** the corner gold set (C4) and the E24 write-path design.
3. **Register:** RC-639, RC-640, RC-644 and RC-645 are C with no fix unit. Trace the other callers of the vendored
   `_store_get` (RC-641) by call path.
