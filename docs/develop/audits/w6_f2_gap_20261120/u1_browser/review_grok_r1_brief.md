# Review brief: W6 f2 U1 browser pass record (TIER: regular, Grok, read-only)

## Hard facts (verified by the main agent this session)
- Repo /home/jo/rf/ragflow_go, branch spike/go-qdrant-rc1, commit 4e9a5bbb4 (docs only). Lab web served at 127.0.0.1:13000,
  build dist-8c871ebcb. You cannot reach the lab, the browser or MySQL; judge from the files.
- U1 is evidence only (no code change) for gap G1 of docs/develop/audits/w6_f2_gap_20261120/enumeration.md.
- The diff under review: /tmp/claude-1000/-home-jo-rf-ragflow-go/564da4df-1ebb-4b54-93ed-36183831d712/scratchpad/u1_diff.txt (record README, the Playwright script smoke_f2.py, the ledger entry).
- Captured evidence: docs/develop/audits/w6_f2_gap_20261120/u1_browser/smoke/ (writes.json, rows.txt, ids.json,
  delete.json, after_delete.txt; PNG screenshots you cannot read). rows.txt contains one SQL error line from a first
  query with a wrong column name; the re-run rows follow.
- Locale scan used for F1: /tmp/claude-1000/-home-jo-rf-ragflow-go/564da4df-1ebb-4b54-93ed-36183831d712/scratchpad/u1_scan.mjs (a copy of the resolver in
  web/src/pages/dataset/setting/fork-profile/__tests__/locale-keys.test.ts, run over the wider directories).
- Shared goldens: internal/service/dataset/testdata/fork_settings_{create,update_vision,update_book}.json.
- Request builder: web/src/pages/dataset/setting/fork-profile/request-body.ts; document dialog writer
  web/src/pages/dataset/dataset/fork-profile/use-set-fork-document-parser.ts; dialog title
  web/src/pages/dataset/dataset/fork-profile/chunk-method-dialog/index.tsx:335.
- Production fork (read-only): /home/jo/rf/ragflow_p1/web/src/locales/en.ts:529, zh.ts:469.
- CodeGraph is indexed here (codegraph CLI, MCP codegraph tools); you may use them. mempalace search/wake-up allowed.

## Question
Does every claim in the README and the ledger entry follow from the captured evidence and the source? In particular:
1. Body claims (create key set = golden; PUT keys = update goldens minus fixture-only avatar/description and the vision
   fixture's artifact_enrichment_enabled; PATCH without pipeline_id/parser_id/parse_type) against writes.json and the
   goldens/builder.
2. Stored-row claims against rows.txt and after_delete.txt.
3. F1: is the root cause (key removed upstream, still in prod, pin scope too narrow) correct, and is the claim that the
   wider scan finds only the two keys sound given the resolver's limits?
4. The harness deviation (intercepted GET /models/default): does it undermine any claim? Any secret in the committed
   evidence (writes.json, ids.json)?
5. Anything the record states as verified that is not.

## Rules
- Read-only. ONE command per call. No pipes, no &&, no ;, no redirects, no "&& true". Use cat/sed -n/grep/head/ls/
  git show/git log/codegraph. To read the diff: cat /tmp/claude-1000/-home-jo-rf-ragflow-go/564da4df-1ebb-4b54-93ed-36183831d712/scratchpad/u1_diff.txt
- Report every verifiable finding in one pass. Each finding in this shape:
  UNIT, VERDICT (BLOCK / FIX / NOTE), REASON, EVIDENCE (file:line or command output), SCOPE (what a fix may touch).
- End with an overall verdict: SHIP / SHIP WITH FIXES / BLOCK, and an "Impact checked" line (what you checked).
