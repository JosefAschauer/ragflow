"""Prepare a test-only Go overlay for the advisor; never edit repository source.

The overlay records declared settings and emitted stage output. It explicitly
does not claim internal parser-default or model-resource equivalence.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess


def replace_once(source, old, new):
    if source.count(old) != 1:
        raise ValueError("capture source changed: expected one exact diagnostic anchor")
    return source.replace(old, new, 1)


def prepare(repo, output):
    source_path = repo.resolve() / "internal/ingestion/task/vision_seam_capture_test.go"
    original = source_path.read_text()
    changed = replace_once(original,
        '\ttemplate = disableTokenizerEmbeddingForTaskTemplate(t, template)\n',
        '\ttemplate = disableTokenizerEmbeddingForTaskTemplate(t, template)\n'
        '\tvar diagnosticTemplate map[string]any\n'
        '\tif err := json.Unmarshal(template, &diagnosticTemplate); err != nil { t.Fatal(err) }\n'
        '\tcomponents := diagnosticTemplate["dsl"].(map[string]any)["components"].(map[string]any)\n'
        '\tgeneralParams := components["GeneralChunker:SixApplesFall"].(map[string]any)["obj"].(map[string]any)["params"].(map[string]any)\n'
        '\tgeneralParams["chunk_token_size"] = 128\n'
        '\tgeneralParams["delimiters"] = []string{"\\n"}\n'
        '\ttemplate, err = json.Marshal(diagnosticTemplate)\n'
        '\tif err != nil { t.Fatal(err) }\n')
    # The historical input lacked an explicit language and run identity bag.
    changed = replace_once(changed,
        'pipe.Run(ctx, map[string]any{"doc_id": docID}, nil)',
        'pipe.Run(ctx, map[string]any{"doc_id": docID, "lang": "English", "kb_id": kbID, "tenant_id": tenantID}, nil)')
    changed = replace_once(changed,
        '\toutput = taskTerminalPayloadFromRunOutput(t, output, "Tokenizer:LegalReadersDecide")\n',
        '\tdiagnosticState, ok := output["state"].(map[string]map[string]any)\n'
        '\tif !ok { t.Fatalf("diagnostic state shape: %T", output["state"]) }\n'
        '\tparserOutput, parserOK := diagnosticState["Parser:HipSignsRhyme"]\n'
        '\tchunkOutput, chunkOK := diagnosticState["GeneralChunker:SixApplesFall"]\n'
        '\tif !parserOK || !chunkOK { t.Fatal("diagnostic stage output missing") }\n'
        '\t// Freeze stage payloads before processOutput mutates index fields.\n'
        '\tparserJSON, err := json.Marshal(parserOutput)\n'
        '\tif err != nil { t.Fatal(err) }\n'
        '\tchunkJSON, err := json.Marshal(chunkOutput)\n'
        '\tif err != nil { t.Fatal(err) }\n'
        '\toutput = taskTerminalPayloadFromRunOutput(t, output, "Tokenizer:LegalReadersDecide")\n')
    changed = replace_once(changed,
        '\t\t"source_name": name, "source_kind": kind, "insert_batches": batches,\n',
        '\t\t"source_name": name, "source_kind": kind, "insert_batches": batches,\n'
        '\t\t"parser_output": json.RawMessage(parserJSON),\n'
        '\t\t"chunkconstruction_output": json.RawMessage(chunkJSON),\n'
        '\t\t"effective_settings": map[string]any{\n'
        '\t\t\t"declared_dsl": json.RawMessage(template), "run_language": "English",\n'
        '\t\t\t"internal_defaults_resolved": false, "resource_equivalence": false,\n'
        '\t\t\t"stage": "emitted_component_output_after_pipeline_run",\n'
        '\t\t},\n')
    changed = subprocess.run(["rtk", "proxy", "gofmt"], input=changed,
                             text=True, capture_output=True, check=True).stdout
    # mkdir refuses reuse; generated paths exist only inside the new directory.
    output.mkdir(parents=False, exist_ok=False)
    replacement = output.resolve() / source_path.name
    replacement.write_text(changed)
    overlay = output.resolve() / "overlay.json"
    overlay.write_text(json.dumps({"Replace": {str(source_path): str(replacement)}}, indent=2) + "\n")
    (output / "provenance.json").write_text(json.dumps({
        "source": str(source_path), "source_sha256": hashlib.sha256(original.encode()).hexdigest(),
        "overlay_sha256": hashlib.sha256(changed.encode()).hexdigest(),
        "runtime_executed": False, "parity_acceptance": False,
    }, indent=2) + "\n")
    return overlay


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[3])
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(prepare(args.repo, args.output))


if __name__ == "__main__":
    main()
