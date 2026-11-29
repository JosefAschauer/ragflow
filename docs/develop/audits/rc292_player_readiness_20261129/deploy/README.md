# RC-292 — lab web deploy (2026-11-29)

- Merge `da41bb363` (branch `lab/rc292-player`: `356c159c4`, `519b1fdf5`, `eee6ac857`); the web tree equals the branch's.
- `vite build --mode production` from the worktree (deps `deps-dd5208c0`, lockfile md5 `dd5208c0…`) →
  `/home/jo/rf/ragflow-go-lab/web/dist-da41bb363` (`vite_build.txt`).
- `current` → `dist-da41bb363` (rollback `dist-9bb7ae214`); `ragflow-go-web-web-1` recreated 10:11Z.
- Checks (`served_check.txt`): served `/` and the entry chunk equal the build; the hook chunks are new and carry the
  unmount `destroy()` call (the previous build's carried none); `/api/v1/system/version` and `/healthz` 200 through
  the proxy; nginx log without error lines.
- Not exercised: a TTS model (none configured in the lab) or a browser playback run. Go binary and sidecar unchanged.
