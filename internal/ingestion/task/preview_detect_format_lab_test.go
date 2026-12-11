package task

import (
	"context"
	"encoding/json"
	"testing"

	"ragflow/internal/ingestion/component"
	"ragflow/internal/ingestion/component/chunker"
)

// TestBuildDebugResultDSL_DetectsCurrentComponentShapes is the U9-0 check: the
// restored detectFormat (which picks the payload by key, not by the
// output_format field that 551ef9272a dropped from component outputs) runs on
// the outputs the current Parser, token Chunker and Tokenizer emit. For each
// it must pick the format the result view renders (json/chunks list editor,
// reading each item's `text`), and the JSON the preview sink stores must carry
// that text.
func TestBuildDebugResultDSL_DetectsCurrentComponentShapes(t *testing.T) {
	ctx := context.Background()

	parserOut, err := (&component.ParserComponent{}).Invoke(ctx, nil, map[string]any{
		"binary": "alpha bravo charlie",
		"name":   "doc.txt",
	})
	if err != nil {
		t.Fatalf("Parser.Invoke: %v", err)
	}

	tokenChunker, err := chunker.NewTokenChunker(nil)
	if err != nil {
		t.Fatalf("NewTokenChunker: %v", err)
	}
	chunkIn := map[string]any{"name": "doc.txt"}
	for k, v := range parserOut {
		chunkIn[k] = v
	}
	chunkOut, err := tokenChunker.Invoke(ctx, nil, chunkIn)
	if err != nil {
		t.Fatalf("TokenChunker.Invoke: %v", err)
	}

	tokIntf, err := component.NewTokenizerComponentWithResolver(
		map[string]any{"search_method": []any{"embedding"}, "fields": []any{"text"}},
		func(context.Context, string, string) (component.Embedder, string, error) {
			t.Fatal("a preview tokenizer (no kb_id) must not resolve an embedder")
			return nil, "", nil
		},
	)
	if err != nil {
		t.Fatalf("NewTokenizerComponentWithResolver: %v", err)
	}
	tokIn := map[string]any{"name": "doc.txt"}
	for k, v := range chunkOut {
		tokIn[k] = v
	}
	tokOut, err := tokIntf.Invoke(ctx, nil, tokIn)
	if err != nil {
		t.Fatalf("Tokenizer.Invoke: %v", err)
	}

	const dsl = `{"components": {
		"Parser:A": {"obj": {"component_name": "Parser", "params": {}}, "downstream": ["TokenChunker:B"]},
		"TokenChunker:B": {"obj": {"component_name": "TokenChunker", "params": {}}, "downstream": ["Tokenizer:C"]},
		"Tokenizer:C": {"obj": {"component_name": "Tokenizer", "params": {}}, "downstream": []}
	}}`
	output := map[string]any{"state": map[string]map[string]any{
		"Parser:A":       parserOut,
		"TokenChunker:B": chunkOut,
		"Tokenizer:C":    tokOut,
	}}
	built, err := BuildDebugResultDSL(dsl, output, true)
	if err != nil {
		t.Fatalf("BuildDebugResultDSL: %v", err)
	}
	raw, err := json.Marshal(built)
	if err != nil {
		t.Fatalf("marshal result DSL: %v", err)
	}
	var stored struct {
		Components map[string]struct {
			Obj struct {
				Params struct {
					Outputs map[string]struct {
						Value json.RawMessage `json:"value"`
						Type  string          `json:"type"`
					} `json:"outputs"`
				} `json:"params"`
			} `json:"obj"`
		} `json:"components"`
	}
	if err := json.Unmarshal(raw, &stored); err != nil {
		t.Fatalf("decode stored DSL: %v", err)
	}
	for id, want := range map[string]string{"Parser:A": "json", "TokenChunker:B": "chunks", "Tokenizer:C": "chunks"} {
		outputs := stored.Components[id].Obj.Params.Outputs
		var format string
		if err := json.Unmarshal(outputs["output_format"].Value, &format); err != nil || format != want {
			t.Errorf("%s: output_format = %q (%v), want %q; payload keys %v", id, format, err, want, keysOf(outputs))
			continue
		}
		var items []map[string]any
		if err := json.Unmarshal(outputs[format].Value, &items); err != nil || len(items) == 0 {
			t.Errorf("%s: %s value is not a non-empty item list: %s", id, format, outputs[format].Value)
			continue
		}
		if text, _ := items[0]["text"].(string); text == "" {
			t.Errorf("%s: first %s item has no text: %v", id, format, items[0])
		}
		if outputs[format].Type != "<class 'list'>" {
			t.Errorf("%s: %s type = %q, want list", id, format, outputs[format].Type)
		}
		t.Logf("%s: output_format=%s items=%d first.text=%q type=%s", id, format, len(items), items[0]["text"], outputs[format].Type)
	}
}

func keysOf[V any](m map[string]V) []string {
	out := make([]string, 0, len(m))
	for k := range m {
		out = append(out, k)
	}
	return out
}
