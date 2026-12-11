# U9-0: restored detectFormat on HEAD component outputs (after 551ef9272a)

Verdict: **PASS — no stop.** Every shape yields a format the result view renders; `detectFormat` unchanged.

Method: `internal/ingestion/task/preview_detect_format_lab_test.go`
(`TestBuildDebugResultDSL_DetectsCurrentComponentShapes`) runs the HEAD `ParserComponent` (text input), the HEAD
token chunker (`chunker.NewTokenChunker`) on the parser output, and the HEAD Tokenizer (embedding-only, no `kb_id`,
the preview shape) on the chunker output. It builds the preview DSL with the restored `BuildDebugResultDSL(dsl,
{state: …}, true)`, marshals it to JSON as the preview sink stores it, and decodes it the way the web reads it
(`obj.params.outputs.output_format.value` → `outputs[key].value`, items' `text`). Run log: `u90_detect_format_run.txt`.

| Component (HEAD) | Payload key in output | Go type of payload | detectFormat picks | stored `type` | first item `text` | Web render path (`web/src/pages/dataflow-result/parser.tsx:24-41`, `components/parse-editer/index.tsx:32,49`) |
|---|---|---|---|---|---|---|
| Parser (text input) | `json` | `[]parser.DocItem` (MarshalJSON → wire map, `doc_item.go:131`) | `json` | `<class 'list'>` | "alpha bravo charlie" | `['json','chunks']` list editor, reads `text` (`json-parser.tsx:11-12`) |
| TokenChunker | `chunks` | chunk carrier | `chunks` | `<class 'list'>` | "alpha bravo charlie" | list editor (`tokenChunker` step) |
| Tokenizer (no kb_id) | `chunks` | `[]map[string]any` (`tokenizer.go:433`) | `chunks` | `<class 'list'>` | "alpha bravo charlie" | Tokenizer has no ParserContainer step at HEAD (`view.tsx` renders parser / tokenChunker / titleChunker / contextGenerator); the END `message` (export JSON) still carries it |

Why 551ef9272a does not break it: the commit dropped the `output_format` *field* from component outputs and
selects payloads by data shape. The restored `detectFormat` never read that field; it picks by key presence in the
fixed priority `chunks, json, text, html, markdown` and *writes* `outputs.output_format` itself, which is what the
web reads. `text`/`html`/`markdown` payloads (other parser families) land in the web's text-editor branch
(`parse-editer/index.tsx:49`), which handles all three keys.

Not exercised here (stated): parser families other than text input (pdf/docx/markdown/html). Their payload keys
are in the same five-key set; the runtime probe (§7) covers one real upload.
