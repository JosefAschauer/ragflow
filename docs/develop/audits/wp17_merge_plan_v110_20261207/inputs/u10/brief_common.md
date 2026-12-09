# U10 trace: shared hard facts (lead-verified 2026-12-09)

- Code under study: worktree `/home/jo/rf/ragflow_go-wp17`, branch `wp17/merge-v110`, HEAD `a6ad1c9b9` (the v1.1.0 merge plus U4).
  Read code THERE, never in `/home/jo/rf/ragflow_go` (pre-merge tree). Read-only: edit nothing in the worktree.
- Upstream tag: `v1.1.0` (`43ee1ef65`). "Lab-written" = a line added or changed by the lab, i.e. present in
  `git -C /home/jo/rf/ragflow_go-wp17 diff v1.1.0 HEAD`. Upstream code identical to the tag is NOT lab-written.
- Upstream commit `085dc5e88` ("REST API show the real error messages") opened error text into response bodies.
  Its diff (non-test) is saved at `/tmp/claude-1000/s/857905405575/scratchpad/u10/085.diff`. D6 adopts that policy for
  upstream errors. U10 asks only: which LAB-WRITTEN error values now reach one of those opened body sinks, and can
  such a value carry a credential, a DSN, a filesystem path, a URL with a query/userinfo, a secret/token, or
  subprocess stderr?
- Lab-added error constructions (`fmt.Errorf|errors.New|panic(`) are listed with HEAD file:line in
  `/tmp/claude-1000/s/857905405575/scratchpad/u10/lab_errs.tsv` (1698 lines).
- Known class facts (lead-read):
  - Lab Qdrant client `internal/engine/qdrant/connector.go:84-130` `send`: `c.http.Do` errors return raw
    (`*url.Error`, text includes the full request URL `http://<qdrant-host:port>/collections/<name>/...`; the endpoint
    refuses userinfo and query at `NewClient:62`); `StatusError.Error()` (`:47`) prints method, path, HTTP status and
    the Qdrant response body.
  - Lab storage changes: `internal/storage/{minio,s3base,gcs,memory,types}.go` (e.g. `ObjectExists`, `ObjectSize`).
  - The api server's `gin.CustomRecovery` (`internal/server/api/server.go:290-295`) writes `fmt.Sprint(recovered)`
    into the body for any panic in a request handler.
- Tools: CodeGraph is indexed and synced for this worktree: run `codegraph callers|callees|explore|node <sym>` from
  `/home/jo/rf/ragflow_go-wp17`. CodeGraph can stop at interfaces (doc engine, storage, model drivers): there use
  `grep` for implementations (`func (.*) MethodName(`) or Serena `find_implementations`. Grep/Read for literals.
- Trace by CALL PATH from the sink, not by "package is imported". A producer counts only if a call path from the
  sink's service call reaches it in api mode (`cmd/ragflow_server.go --api`).

## Output shape (write incrementally to your named file)
For each sink assigned to you, one block:
```
SINK <id> <handler file:line> — what is printed (err.Error(), %v, message field)
  service call: <fn> (file:line)
  LAB PRODUCERS reachable (each): <file:line> <the error text/format> | reach: <call chain, file:line per hop> |
     CONTENT: <what variable parts it can carry> | CLASS: credential / DSN / fs-path / URL(host only) / URL(query or userinfo) / secret / stderr / storage bucket+key / identifiers only / user input only
  UPSTREAM-ONLY: yes/no (yes = every error reaching it is produced by code identical to v1.1.0)
```
Then a short "Not traced / unsure" list with the reason. Facts only, each with file:line or command output.
No fixes, no verdicts on policy.
