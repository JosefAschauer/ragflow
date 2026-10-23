package document

import (
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/entity"
)

// TestForkPatchStoresGosParserID pins review_f_d finding 8: the document list
// answers a fork document's stored "general" as chunk_method "naive", and the
// lab's dialog sends it back. On a fork-profile document the PATCH write path
// translates the fork's id through entity.BuiltinParserAliases, so a re-save
// of "naive" is no parser change (no admission, purge or reset) and a
// parse_type re-save stores "general"; a plain dataset keeps upstream's
// behaviour.
func TestForkPatchStoresGosParserID(t *testing.T) {
	setStored := func(f *reparseFixture, parserID string) {
		t.Helper()
		if err := f.db.Model(&entity.Document{}).Where("id = ?", "doc-1").Update("parser_id", parserID).Error; err != nil {
			t.Fatal(err)
		}
	}
	reload := func(f *reparseFixture) *entity.Document {
		t.Helper()
		doc, err := f.svc.documentDAO.GetByID(t.Context(), f.db, "doc-1")
		if err != nil {
			t.Fatal(err)
		}
		return doc
	}

	t.Run("chunk_method naive re-save is no change", func(t *testing.T) {
		f := newReparseFixture(t)
		f.forkDataset("kb-1")
		f.document("doc-1", "kb-1")
		setStored(f, "general")
		before := f.snapshot()
		if code, err := f.patch(&UpdateDatasetDocumentRequest{ChunkMethod: sptr("naive")}, "chunk_method"); code != common.CodeSuccess || err != nil {
			t.Fatalf("PATCH = %v, %v", code, err)
		}
		if len(f.admitter.calls) != 0 {
			t.Fatalf("a re-save of the same parser was admitted as a reset: %+v", f.admitter.calls)
		}
		f.assertUntouched(before)
	})

	t.Run("parse_type builtin stores general", func(t *testing.T) {
		f := newReparseFixture(t)
		f.forkDataset("kb-1")
		f.document("doc-1", "kb-1")
		setStored(f, "book")
		parseType := 1
		if code, err := f.patch(&UpdateDatasetDocumentRequest{ParseType: &parseType, ParserID: sptr("naive")}, "parse_type", "parser_id"); code != common.CodeSuccess || err != nil {
			t.Fatalf("PATCH = %v, %v", code, err)
		}
		if doc := reload(f); doc.ParserID != "general" || doc.Progress != 0 {
			t.Fatalf("stored parser_id = %q (progress %v), want general after the reset", doc.ParserID, doc.Progress)
		}
		if len(f.admitter.calls) != 1 {
			t.Fatalf("admission calls %+v; want one", f.admitter.calls)
		}
	})

	t.Run("plain dataset keeps upstream", func(t *testing.T) {
		f := newReparseFixture(t)
		ensureTestTenantOwner(t, "tenant-1", "tenant-1")
		insertTestKB(t, "kb-1", "tenant-1", 0, 0, 0)
		f.document("doc-1", "kb-1")
		setStored(f, "general")
		if code, err := f.patch(&UpdateDatasetDocumentRequest{ChunkMethod: sptr("naive")}, "chunk_method"); code != common.CodeSuccess || err != nil {
			t.Fatalf("PATCH = %v, %v", code, err)
		}
		if doc := reload(f); doc.ParserID != "naive" {
			t.Fatalf("plain dataset stored parser_id = %q, want upstream's naive", doc.ParserID)
		}
	})
}
