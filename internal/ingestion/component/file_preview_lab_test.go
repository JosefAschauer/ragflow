package component

import (
	"bytes"
	"context"
	"testing"
)

// TestFileComponent_PreviewBinaryReachesParser pins the pipeline-preview file
// hand-off (P-C1): with in-memory bytes and no doc_id, FileComponent.Invoke
// emits them as `binary` and the Parser's readParserBinary returns those bytes
// without a storage lookup (nil DB, no bucket/path/doc_id).
func TestFileComponent_PreviewBinaryReachesParser(t *testing.T) {
	payload := []byte("preview body text")
	c, err := NewFileComponent(nil)
	if err != nil {
		t.Fatalf("NewFileComponent: %v", err)
	}
	out, err := c.Invoke(context.Background(), nil, map[string]any{
		"binary": payload,
		"name":   "upload.txt",
	})
	if err != nil {
		t.Fatalf("File.Invoke with preview bytes: %v", err)
	}
	if got, _ := out["name"].(string); got != "upload.txt" {
		t.Fatalf("name = %q, want upload.txt", got)
	}
	if _, has := out["doc_id"]; has {
		t.Fatalf("preview File output carries doc_id: %v", out)
	}
	got, ok := out["binary"].([]byte)
	if !ok || !bytes.Equal(got, payload) {
		t.Fatalf("File output binary = %#v, want the uploaded bytes", out["binary"])
	}
	_, data, err := readParserBinary(context.Background(), nil, out)
	if err != nil {
		t.Fatalf("readParserBinary: %v", err)
	}
	if !bytes.Equal(data, payload) {
		t.Fatalf("readParserBinary = %q, want %q", data, payload)
	}

	// A persist-shaped File output carries no binary: the Parser never sees
	// preview bytes outside a preview run.
	persist, err := c.Invoke(context.Background(), nil, map[string]any{
		"file": []any{map[string]any{"name": "a.txt", "id": "f1"}},
	})
	if err != nil {
		t.Fatalf("File.Invoke persist-shaped: %v", err)
	}
	if _, has := persist["binary"]; has {
		t.Fatalf("persist-shaped File output carries binary: %v", persist)
	}
}
