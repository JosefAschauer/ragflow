# Review brief: W6 f2 gap enumeration (TIER: regular, Grok, read-only)

## Hard facts (verified by the main agent this session)
- Repo /home/jo/rf/ragflow_go, branch spike/go-qdrant-rc1. The enumeration is
  docs/develop/audits/w6_f2_gap_20261120/enumeration.md (commit c408c7adb; its r1 review review_enum_r1.md was the
  in-model fallback, not an independent model; this pass replaces it as the independent review).
- Lab web build dist-8c871ebcb. Since the enumeration, U1 (browser pass, docs/develop/audits/w6_f2_gap_20261120/
  u1_browser/README.md) found F1: the document chunk-method dialog title is the raw key knowledgeDetails.chunkMethod
  (key removed by upstream #21408, 4cb2e5abf; prod has it). The enumeration did not list it.
- The fork (production) web is /home/jo/rf/ragflow_p1/web (read-only reference). Lab web: web/.
- Go routes: internal/router/router.go. Coverage handlers: internal/handler (forkEval), internal/forkeval/.
- CodeGraph is indexed (codegraph CLI and MCP tools); mempalace search / wake-up allowed.
- To read the commit: cat /tmp/claude-1000/-home-jo-rf-ragflow-go/564da4df-1ebb-4b54-93ed-36183831d712/scratchpad/enum_diff.txt

## Question
Is the enumeration complete and correct enough to build units U2 (locale/dead-text cleanup) and U3 (corpus gaps
page) on? Check: every "done"/"absent"/"present" cell against the source; the file:line citations; the G8 claim about
the two source-anchor slices in artifact-enrichment-toggle.test.ts; the G3 claim about the Go coverage answer
(unprobed bucket, failed_queries) against internal/forkeval; and whether other fork-web gaps in the dataset area are
missing (F1 shows the inventory missed raw-key defects outside setting/fork-profile).

## Rules
- Read-only. ONE command per call. No pipes, no &&, no ;, no redirects, no "&& true". Use cat/sed -n/grep/rg/head/
  ls/find/git show/git log/codegraph.
- Report every verifiable finding in one pass, each as: UNIT, VERDICT (BLOCK / FIX / NOTE), REASON, EVIDENCE
  (file:line or command output), SCOPE.
- End with SHIP / SHIP WITH FIXES / BLOCK and an "Impact checked" line.
