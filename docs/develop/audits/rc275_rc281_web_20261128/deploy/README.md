# RC-275 port + RC-281 — lab web deploy (2026-11-28)

- Merge `9bb7ae214` (branch `lab/rc275-web`: `ebd854022`, `a654c7dcf`); the web tree equals `a654c7dcf`'s.
- `vite build --mode production` from the worktree (deps `deps-dd5208c0`, lockfile md5 `dd5208c0…`) →
  `/home/jo/rf/ragflow-go-lab/web/dist-9bb7ae214` (`vite_build.txt`).
- `current` → `dist-9bb7ae214` (rollback `dist-5fac413c6`); `ragflow-go-web-web-1` recreated 19:05Z.
- Checks (`served_check.txt`): served `/` equals the built `index.html`; the entry chunk `entry/js/index-BpJL6pbF.js`
  served equals the built file; the served `logic-hooks` chunk contains `audioSeq`; `/api/v1/system/version` and
  `/api/v1/system/healthz` 200 through the web proxy; nginx log without error lines.
- Not exercised: a TTS model (none configured in the lab) or a browser playback run. Go binary and sidecar unchanged
  (`7ffbd6af`, manifest `d59c4327`).
