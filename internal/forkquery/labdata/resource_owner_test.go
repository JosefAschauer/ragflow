package labdata

import "testing"

// TestImportedResourcesCarryTheirOwner pins the importer's user_id on the
// resource rows upstream's backfill covers (#21914): the creator, else the
// tenant for datasets and files; the creator for documents.
func TestImportedResourcesCarryTheirOwner(t *testing.T) {
	s := func(v string) *string { return &v }
	for _, c := range []struct {
		name      string
		createdBy string
		want      func(Row) string
	}{
		{"creator", "user-1", func(Row) string { return "user-1" }},
		{"no creator", "", func(r Row) string { return *r["tenant_id"] }},
	} {
		kbRow := fixtureKnowledgebaseRow()
		kbRow["created_by"] = s(c.createdBy)
		kb, err := mapKnowledgebase(kbRow, KBCounts{}, nil)
		if err != nil {
			t.Fatalf("%s: mapKnowledgebase: %v", c.name, err)
		}
		if want := c.want(kbRow); kb.UserID != want {
			t.Errorf("%s: knowledgebase.user_id %q; want %q", c.name, kb.UserID, want)
		}
		fileRow := fixtureFileRows()[0]
		fileRow["created_by"] = s(c.createdBy)
		f, err := mapFile(fileRow)
		if err != nil {
			t.Fatalf("%s: mapFile: %v", c.name, err)
		}
		if want := c.want(fileRow); f.UserID != want {
			t.Errorf("%s: file.user_id %q; want %q", c.name, f.UserID, want)
		}
	}
	docRow := fixtureDocumentRow()
	docRow["created_by"] = s("user-1")
	doc, err := mapDocument(docRow, 0)
	if err != nil {
		t.Fatalf("mapDocument: %v", err)
	}
	if doc.UserID != "user-1" {
		t.Errorf("document.user_id %q; want user-1", doc.UserID)
	}
}
