package chunker

import (
	"context"
	"fmt"
	"testing"

	"ragflow/internal/agent/runtime"
	"ragflow/internal/ingestion/component/globals"
	"ragflow/internal/ingestion/component/schema"
)

// TestImageUploadDecorator_DebugSkipsUpload verifies that a preview run
// (empty kb_id) does NOT upload the chunk image to storage, while still
// dropping the raw image bytes. This keeps the preview path free of storage
// side effects and the raw bytes are not held until a persist stage. An empty
// kb_id only occurs in a pipeline preview; ingestion always supplies a KB.
func TestImageUploadDecorator_DebugSkipsUpload(t *testing.T) {
	prev := ChunkImageUploader
	ChunkImageUploader = func(_ context.Context, _, _ string, _ []byte) (string, error) {
		t.Fatalf("ChunkImageUploader must not be called in a debug run")
		return "", nil
	}
	t.Cleanup(func() { ChunkImageUploader = prev })

	comp, err := NewOneChunker(nil)
	if err != nil {
		t.Fatalf("NewOneChunker: %v", err)
	}
	decorated := &imageUploadDecorator{inner: comp}

	inputs := map[string]any{
		"name":   "doc.pdf",
		"kb_id":  "", // debug mode: no KB -> no upload
		"doc_id": testDocID,
		"chunks": []map[string]any{
			{"text": "a cropped figure", "image": "data:image/png;base64," + pngBase64},
		},
	}
	out, err := decorated.Invoke(context.Background(), nil, inputs)
	if err != nil {
		t.Fatalf("decorated Invoke: %v", err)
	}
	chunks, ok := schema.ChunkCarrierToMaps(out["chunks"])
	if !ok || len(chunks) == 0 {
		t.Fatalf("expected chunks in output, got %#v", out)
	}
	ck := chunks[0]
	if _, stillHas := ck["image"]; stillHas {
		t.Errorf("raw image should be dropped in debug run, but ck[\"image\"] is still present")
	}
	if id, _ := ck["img_id"].(string); id != "" {
		t.Errorf("img_id should not be set in debug run, got %q", id)
	}
}

// TestImageUploadDecorator_DebugCapsChunks pins the preview chunk cap: when
// CanvasState.Globals carries debug_chunk_cap (>=1), the decorator truncates
// the chunker output to the leading N chunks. This is the single choke point
// that every chunker variant flows through, so the cap applies regardless of
// which variant produced the chunks. The test drives a stub chunker
// (deterministic output) through the decorator with a ctx that has the cap
// set, and asserts only the first N chunks survive.
func TestImageUploadDecorator_DebugCapsChunks(t *testing.T) {
	const capN = 3
	src := make([]map[string]any, 0, 6)
	for i := 0; i < 6; i++ {
		src = append(src, map[string]any{
			"text": fmt.Sprintf("chunk-%d", i),
		})
	}
	decorated := &imageUploadDecorator{inner: &stubChunker{chunks: src}}

	inputs := map[string]any{
		"name":   "doc.pdf",
		"kb_id":  "", // debug run
		"doc_id": testDocID,
	}

	st := &runtime.CanvasState{Globals: map[string]any{globals.DebugChunkCapKey: capN}}
	ctx := runtime.WithState(context.Background(), st)

	out, err := decorated.Invoke(ctx, nil, inputs)
	if err != nil {
		t.Fatalf("decorated Invoke: %v", err)
	}
	chunks, ok := schema.ChunkCarrierToMaps(out["chunks"])
	if !ok {
		t.Fatalf("chunks missing or wrong type: %#v", out["chunks"])
	}
	if len(chunks) != capN {
		t.Fatalf("len(chunks) = %d, want %d (debug chunk cap not applied)", len(chunks), capN)
	}
	for i, ck := range chunks {
		want := fmt.Sprintf("chunk-%d", i)
		if got, _ := ck["text"].(string); got != want {
			t.Errorf("chunks[%d].text = %q, want %q (wrong chunk kept after truncation)", i, got, want)
		}
	}
}
