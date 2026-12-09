package document

import (
	"testing"

	"ragflow/internal/service"

	"gorm.io/gorm"
)

// parseLockHeld reports whether docID's parse lock (lockDocumentParse) is
// held right now.
func parseLockHeld(docID string) bool {
	documentParseLocks.Lock()
	lock := documentParseLocks.locks[docID]
	documentParseLocks.Unlock()
	if lock == nil {
		return false
	}
	if lock.mu.TryLock() {
		lock.mu.Unlock()
		return false
	}
	return true
}

// TestSyncSkipRealignsTheNameUnderTheParseLock pins PLAN §1 DS: an unchanged
// synced source whose name moved is renamed inside ensureSyncDocumentPostWrite,
// while lockDocumentParse(docID) is held, like every other write of a synced
// document; with or without auto-parse. An unchanged name writes no name
// (control).
func TestSyncSkipRealignsTheNameUnderTheParseLock(t *testing.T) {
	for _, c := range []struct {
		name      string
		autoParse bool
		title     string
		want      string
	}{
		{"renamed, auto_parse", true, "renamed", "renamed.pdf"},
		{"renamed, no auto_parse", false, "renamed", "renamed.pdf"},
		{"same name", true, "source", ""},
	} {
		t.Run(c.name, func(t *testing.T) {
			f, _ := newInterleavedSync(t)
			in := f.input("kb-1", "doc-1", syncBlob0, "", c.autoParse)
			in.SourceDocument.SemanticIdentifier = c.title
			isRename := updates([]string{"name"})
			var renames, unlocked []string
			if err := f.db.Callback().Update().Before("gorm:update").Register("test:ds-rename", func(tx *gorm.DB) {
				if tx.Statement.Table != "document" || !isRename(tx.Statement.Dest) {
					return
				}
				name, _ := tx.Statement.Dest.(map[string]any)["name"].(string)
				renames = append(renames, name)
				if !parseLockHeld("doc-1") {
					unlocked = append(unlocked, name)
				}
			}); err != nil {
				t.Fatal(err)
			}
			t.Cleanup(func() { _ = f.db.Callback().Update().Remove("test:ds-rename") })
			result, err := f.upsert(in)
			if err != nil || result.Action != service.DocumentActionSkipped {
				t.Fatalf("upsert = %+v, %v; want skipped", result, err)
			}
			if len(unlocked) != 0 {
				t.Fatalf("renames %v; %v ran without the parse lock", renames, unlocked)
			}
			if c.want == "" {
				if len(renames) != 0 {
					t.Fatalf("renames %v, want none for an unchanged name", renames)
				}
				return
			}
			if len(renames) != 1 || renames[0] != c.want || stringValue(f.row("doc-1").Name) != c.want {
				t.Fatalf("renames %v, stored name %q; want one rename to %q", renames, stringValue(f.row("doc-1").Name), c.want)
			}
		})
	}
}
