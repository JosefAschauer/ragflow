# Review brief: W6 f2 U2 design (TIER: regular, Grok, read-only)

## Hard facts (verified by the main agent this session)
- Repo /home/jo/rf/ragflow_go, branch spike/go-qdrant-rc1. Design under review:
  docs/develop/audits/w6_f2_gap_20261120/u2_design.md (uncommitted; read it with cat). Its hard-facts block lists what
  is verified. No code is written yet.
- Lab web: web/src. Production fork (read-only reference): /home/jo/rf/ragflow_p1/web/src.
- Jest cannot run react-markdown / rehype plugins (ESM-only); every suite mocks them. Real sanitizer behaviour is
  pinned outside Jest by docs/develop/audits/rc192_web_jest_20261118/pipeline_replay.mjs.
- The five assistant renderers and the two other react-markdown users are listed in the design; the sanitizer lives in
  web/src/constants/markdown-rehype-plugins.ts.
- CodeGraph is indexed (codegraph CLI and MCP tools); mempalace search / wake-up allowed.

## Question
Is the design correct and complete enough to implement on the first attempt? In particular:
1. Is the sanitizer contract (raw at [0], sanitizer at [1], exactly once, katex after, urlTransform identity with a
   distinct mock) right for every renderer and every plugin-list branch? Any renderer or branch missed? Is the census
   rule (react-markdown importer + rehype-raw => must be pinned) sound, and can it be gamed or give false positives?
2. Locale pin: do recursive scan + en AND zh + no string-default skip hold against the current files (are there zh gaps
   the design does not foresee)? Is the resolver's per-scope logic still right in the newly scanned files?
3. G8 anchor move and the G4 tooltip edit: correct targets?
4. Mutant list: does each mutant actually bite on the proposed pins? Missing mutants?
5. Anything that would make implementation fail or a pin pass vacuously.

## Rules
- Read-only. ONE command per call. Keep shell regexes simple (no `{`, `$` anchors or `\` escapes in rg/grep patterns; use fixed strings with -F where possible). `find` with compound predicates (-o, -not, -exec) is denied and ENDS the run: list files with `rg --files <dir>` or `ls -R <dir>` instead. No pipes, no &&, no ;, no redirects, no "&& true". Use cat/sed -n/grep/rg/head/
  ls/find/git show/git log/codegraph.
- Report every verifiable finding in one pass, each as: UNIT, VERDICT (BLOCK / FIX / NOTE), REASON, EVIDENCE
  (file:line or command output), SCOPE.
- End with SHIP / SHIP WITH FIXES / BLOCK and an "Impact checked" line.

## Scan results supplied by the main agent (node is NOT allowed; do not try to recompute with it)
The pin's resolver (copy: /tmp/claude-1000/-home-jo-rf-ragflow-go/564da4df-1ebb-4b54-93ed-36183831d712/scratchpad/scan2.mjs), run recursively over setting/fork-profile and dataset/dataset/fork-profile,
without the string-default skip, checking en and zh. Output: /tmp/claude-1000/-home-jo-rf-ragflow-go/564da4df-1ebb-4b54-93ed-36183831d712/scratchpad/zhgap.txt (cat it).
- en missing: exactly 15 = the 13 knowledgeConfiguration.ocr* keys, knowledgeDetails.chunkMethod, and
  knowledgeConfiguration.enableAutoGenerateTip (dead code, deleted by G8).
- zh missing: 83 keys. 24 of them exist in prod zh (/tmp/claude-1000/-home-jo-rf-ragflow-go/564da4df-1ebb-4b54-93ed-36183831d712/scratchpad/zh_port.txt: 13 OCR, chunkMethod, 10 graphRag* keys), 59 are
  missing in prod zh too (graphRag* 33, tableColumn* 10, artifactEnrichment*/enrichment* 8, elementGrouping* 3,
  headingPrefix* 2, overlappedPercent, tocExtraction, enableAutoGenerateTip).
- i18n fallbackLng is the default language (en) in web/src/locales/config.ts, so a zh gap shows English, not a raw key.
Proposed amendment (the main agent's, review it too): en is required for every scanned key; zh: port the 24 prod values
verbatim; the remaining zh gap is a ratchet (the pin asserts the zh-missing set equals a recorded list exactly, so a
new gap or a fixed one fails until the list is updated) plus a Low register entry (prod + lab, untranslated zh).
Also: the toggle slice in artifact-enrichment-toggle.test.ts ends at 'export function HeadingPrefixToggle' (not
ImageContextWindow), so its checked={!!field.value} assertion is isolated; the VLM slice ends at ImageContextWindow.
