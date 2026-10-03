package service

import (
	"strings"
	"testing"
)

// Rebase invariant L12 (fork invariant 161): the PDF outline is document
// structure, never a rendered document attribute.

func TestAttachDocMetaToChunksDropsStructuralKeys(t *testing.T) {
	outline := []interface{}{map[string]interface{}{"ord": 0, "title": "Intro", "depth": 0, "page": 1}}
	meta := DocMetaMap{"doc-1": {"author": "alice", "outline": outline}, "doc-2": {"outline": outline}}
	chunks := []map[string]interface{}{{"id": "doc-1"}, {"id": "doc-2"}}
	AttachDocMetaToChunks(chunks, meta, nil)
	got, _ := chunks[0]["document_metadata"].(map[string]interface{})
	if got["author"] != "alice" || got["outline"] != nil {
		t.Fatalf("document_metadata = %#v, want attributes only", got)
	}
	if _, attached := chunks[1]["document_metadata"]; attached {
		t.Fatal("outline-only metadata must not attach")
	}
	if _, kept := meta["doc-1"]["outline"]; !kept {
		t.Fatal("stored metadata must not be mutated")
	}

	chunks = []map[string]interface{}{{"id": "doc-1"}}
	AttachDocMetaToChunks(chunks, meta, []string{"outline"})
	if _, attached := chunks[0]["document_metadata"]; attached {
		t.Fatal("a field filter must not re-admit the outline")
	}
}

func TestFormatChunkEntryOmitsStructuralKeys(t *testing.T) {
	entry := formatChunkEntry(SourcedChunk{Content: "body", DocumentMetadata: map[string]interface{}{
		"author": "alice", "outline": []interface{}{"Intro"}}}, 0)
	if !strings.Contains(entry, "author: alice") || strings.Contains(entry, "outline") {
		t.Fatalf("entry = %q", entry)
	}
}
