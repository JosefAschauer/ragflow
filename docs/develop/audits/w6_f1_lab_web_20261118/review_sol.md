# W6 f1 lab web review (sol, 2026-11-18)

Reviewer: codex gpt-6.1-sol (profile: default). Every finding was checked by the agent against the code.
Scope: the uncommitted files docker/compose.go-web.yml, docker/nginx/ragflow.go-lab.conf and design.md. docker/nginx/proxy.conf is mounted unchanged.
Raw Codex output: /tmp/ragflow-go-codex-review-w6f1.out

## Impact checked
- No Go symbols change. CodeGraph does not index yaml or nginx files, so this check is a literal grep: nothing outside the three files references compose.go-web.yml, ragflow.go-lab.conf or web-ingress.
- The external network name `ragflow-go-lab_qdrant-go-private` matches compose.go-app.yml:46-47. The `ragflow-api` alias is declared on that `lab` network (compose.go-app.yml:76-77). The network exists live, and `ragflow-go-lab_web-ingress` does not exist yet.
- Admin registers `/api/v1/admin` (internal/admin/router.go:45). The api registers `/api/v1` plus `/health` (internal/router/router.go:171-261). No Go code reads Request.Host or X-Forwarded-Host.

## Findings
F1 | UNIT upload path | VERDICT FAIL (Medium) | REASON proxy.conf disables response buffering only. Request buffering stays on, so nginx spools any multipart body larger than client_body_buffer_size to /tmp/client_temp. That directory sits on a 256m tmpfs, which also counts against the 512m memory limit. nginx itself allows 1024M, and Go allows 1 GiB per multipart request and 128 MiB per document. The SPA puts every selected file into one FormData. So uploading three 100 MiB PDFs in one go returns HTTP 500 from nginx before Go sees the request. | EVIDENCE ragflow.go-lab.conf:19,21; compose.go-web.yml:24-26; proxy.conf:6; internal/common/http.go:61-70; web/src/hooks/use-document-request.ts:153-156 | SCOPE add `proxy_request_buffering off;` to the three proxy locations in ragflow.go-lab.conf (preferred). Alternatively, cap client_max_body_size below what the tmpfs and memory limit can hold. A larger tmpfs alone does not fix it.
F2 | UNIT deploy model wording | VERDICT FAIL (Low) | REASON Docker follows the `current` symlink when it sets up the bind mount at each container start, not at create time. So a plain `docker compose restart`/`start` after `current` was re-pointed switches the bundle without a recreate, and rollback depends on where the symlink points at the next start. Not reproduced live: Codex cited the moby mount setup. | EVIDENCE compose.go-web.yml:7-8; design.md:46-50 | SCOPE wording only: "resolved when the container starts; a running container keeps the old tree". The procedure itself (re-point, then recreate) stays correct.

## Verified clean
- `proxy_pass` with a variable and no URI passes the client URI and query through unchanged. `resolver 127.0.0.11` is valid on a user-defined network. The upstreams are constants (conf:42-43), so the proxy cannot be steered.
- `^~` longest-prefix matching: /api/v1/admin beats /api/, and neither falls through to the regex locations. /api/v1/adminX also matching the admin prefix is the same behaviour as vite.config.ts:47 and ragflow.conf:13.
- `Host $host` drops :13000, but no Go code builds URLs from Host. The SPA's /document/:id is a client route and is served by `location /`.
- SSE: buffering off, HTTP/1.1 and 3600 s timeouts. gzip_types does not include text/event-stream. add_header is not inherited across the sibling locations, and the try_files fallback re-enters `location /` and gets no-store.
- Unprivileged runtime: pid and all five temp paths are under /tmp, `-e stderr` is supported in nginx 1.31, and there is no `user` directive. The `nginx -t` run with the same uid and mounts covered opening the logs. Bundle files are 664 and directories 775, so uid 33 can read them.
- Network: the publish is on 127.0.0.1 only (Docker 29.1.3). web-ingress gives only the web container outbound NAT and a route to the host gateway, not the lab containers. Acceptable under D4. Optional hardening: `com.docker.network.bridge.enable_ip_masquerade: "false"` on web-ingress (not tested).

## Tests touched
None. A config-only change. The checks after `up` are listed in design.md §Verification.

## Verdict
SHIP WITH FIXES (F1. F2 is a wording fix.)
