# Review a2 diff r1 (in progress)

Scope: /home/jo/rf/ragflow_go-a2 `git diff` vs 4ec0a6fbd + untracked internal/engine/qdrant/getchunk_missing_test.go.

## Self-check notes (before Codex)
- StatusError.Error(): `qdrant %s %s: HTTP %d: %s` over (method, u.Path, StatusCode, data []byte) -- same verbs, same args, same types as the old fmt.Errorf. Byte-identical.
- send/request errors: no errors.Is/As, type switch or err.Error() string match on qdrant client errors in internal/engine/qdrant (non-test) or elsewhere (grep "qdrant ", "HTTP %d", "Not found: Collection").
- 404 mapping only at docengine.go:508-511 (GetChunk). G5 pins UpdateChunks keeps it as error.
- fixtureClient is a synchronous RoundTripper: the `calls` slice has no race.

## Codex gpt-6.1-sol (profile default), raw: /tmp/claude-1000/-home-jo-rf-ragflow-go/e02138fc-a418-4ffa-8d1c-316e6651f82c/scratchpad/codex_a2_diff_r1.out
- No findings. Checked both send callers, 27 request sites, 12 production GetChunk sites. Verdict SHIP (could not run tests: Docker denied).
- Tree left unchanged (git status: only the expected M connector.go, M docengine.go, ?? getchunk_missing_test.go, ?? .codegraph/).

## Verified (reviewer)
- All 12 production GetChunk callers handle (nil, nil): chunk.go:603 "chunk not found"; chunk.go:1144 "invalid chunk format" before any write (design amendment F2); chat_session.go:960 ok-check; embedding.go:97 "was not found" (still CodeServerError); embedding.go:252 continue; memory.go:1147 res==nil -> ResourceNotFound; file_commit.go:677/728 empty content; dataset_artifact_service.go:358, knowledge_compiler_wiring.go:939, writer.go:378 empty content; wikisearch engine_service.go:161 skip.
- Fork qdrant_conn.py@9b5b74784 :1292-1312: status_code==404 -> [] -> None. Go matches (status only, G6).

## Findings
None.

## Verdict
SHIP.
