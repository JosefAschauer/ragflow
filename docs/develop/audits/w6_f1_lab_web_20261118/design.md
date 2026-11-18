# W6 f1: serve the lab web (2026-11-18)

The handover `handover_20261118_lab_next.md` item 1 asked for a "lab web rebuild". There was no lab web to rebuild:
no container serves `web/`, nothing is published, and the Go router serves no static files. This is the first
build of W6 f1 from `vision_critical_path_20261018/plan_v2.md` §W6. Operator decision D4 (`decisions.md`) covers
the topology: an nginx lab web on 127.0.0.1 only.

## Facts that shape the design (checked 2026-11-18)

- Host `:9380`/`:9381` belong to production (`ragflow_test` publishes `0.0.0.0:9380`, `:9384->9381`). The Vite
  dev proxy (`web/vite.config.ts`) targets `127.0.0.1:9380/9381`, so a host `npm run dev` would drive production.
  Ruled out.
- The lab network `ragflow-go-lab_qdrant-go-private` is `Internal=true`, and every other lab network is too, except
  `answer-chat-uplink`. An internal-only container cannot publish a port, so the web container needs a second,
  non-internal bridge that only it joins.
- The lab api has the alias `ragflow-api` on the lab network and listens on `0.0.0.0:9380`. Admin shares the
  api's namespace (`network_mode: service:api`) on `0.0.0.0:9381`.
- `ragflow-go-lab-app:local` ships nginx 1.31.0 (`/usr/sbin/nginx`, `/etc/nginx/mime.types`). No image is pulled.
- The SPA calls three prefixes: `/api/v1` (`restAPIv1`), `/v1` (`webAPI`, `web/src/utils/api.ts`) and
  `/api/v1/admin`. They are the same three prefixes the Vite proxy maps.
- `127.0.0.1:13000` is free; `compose.go-stack.yml` reserves 13000 as future ingress.

## Design

- `docker/compose.go-web.yml` is its own project, `ragflow-go-web`, with one service, `web`. It is never combined
  with `compose.go-app.yml`, so no app container is recreated.
  - Image `ragflow-go-lab-app:local`, entrypoint nginx with `-e stderr` and `daemon off`.
  - The same hardening as the app: read-only root, `cap_drop: ALL`, `no-new-privileges`, init. It runs as user
    33:33 (www-data), with a 256 MB tmpfs at `/tmp` and 512 MB of memory, 1 CPU and 64 pids.
  - Networks: the external lab network (to reach `ragflow-api`) and a new non-internal bridge
    `ragflow-go-lab_web-ingress` that carries only the published port `127.0.0.1:13000:8080`.
- `docker/nginx/ragflow.go-lab.conf` is a complete nginx main config:
  - pid, temp paths and logs go to `/tmp`, stderr and stdout; it listens on 8080 (no `NET_BIND_SERVICE`);
  - `^~` prefix locations send `/api/v1/admin` to `ragflow-api:9381`, and `/api/` and `/v1/` to
    `ragflow-api:9380`;
  - `proxy_pass` uses a variable with `resolver 127.0.0.11 valid=10s`, so an api recreate does not leave nginx on
    a stale address;
  - the SPA, chunk-route and immutable-asset locations are copied from `docker/nginx/ragflow.conf`;
  - `docker/nginx/proxy.conf` is mounted unchanged: 3600 s read and send timeouts, buffering off for SSE.
- The bundle is built outside the repository:
  - `npx vite build --mode production --outDir /home/jo/rf/ragflow-go-lab/web/dist-<commit>`, with `web/node_modules`
    linked to a lab-owned clean install, `/home/jo/rf/ragflow-go-lab/web/deps-<lockfile md5 prefix>`. The link is
    removed after the build.
  - The install is `npm ci --legacy-peer-deps=false`. The host npm config sets `legacy-peer-deps=true`, which leaves
    out `monaco-editor`, a peer dependency the build copies (the borrowed u7w install lacks it; the first build failed).
  - The symlink `/home/jo/rf/ragflow-go-lab/web/current` points at the deployed bundle. Docker resolves it each time
    the container starts; a running container keeps the tree it started with (sol F2).
  - `proxy_request_buffering off` streams uploads to the backend, because a spooled body would land in the `/tmp`
    tmpfs, which counts against the memory limit (sol F1).
  - Deploy: build, re-point `current`, recreate `web`. Rollback: re-point `current` to the previous bundle and
    recreate.
  - Editing the config or `proxy.conf` (single-file bind mounts) also needs a recreate: the mount keeps the old inode.

## Verification

1. `nginx -t` in a `--network none` throwaway container with the same user and mounts (done: syntax ok).
2. The bundle is built from the recorded HEAD and carries unit B: `chunk/js/navigate-hooks-*.js` contains
   `\{2,}([[\]()])`, and no file contains the old lookbehind.
3. After `up`: `/` answers 200 with `Cache-Control: no-store`; a hashed asset answers 200 with immutable caching; a
   missing asset answers 404; `/api/v1/system/version` (or any API route) is answered by the lab api, not by the
   SPA fallback; `/api/v1/admin/...` reaches admin.
4. The published port is on 127.0.0.1 only (`docker port`, `ss`).
5. The resolver works across an api recreate. It is not exercised now: the api is not recreated for this unit, and
   recreating it only to test this is not justified. Recorded as unverified.
6. Browser smoke (Playwright, Chrome): log in with a lab account. Then the RC-191 Escape path in the
   apply-parser-settings dialog, and one chat answer with inline math (unit B).

## Out of scope

f2 (fork dataset forms), f3/f3b (chat citation UI), any change to `compose.go-app.yml` or the app containers.
