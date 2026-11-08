package document

import (
	"strings"
	"testing"

	"ragflow/internal/entity"
)

// TestRenameNameLimitFollowsTheEngine pins the document rename's length rule
// (PUT /documents/:id and the dataset-document PATCH): on the fork-profile
// engine the fork's 255 bytes (validation_utils.py; the sidecar refuses a
// longer source name at every later parse), elsewhere upstream's 255
// characters (#22020). A name that passes the length check stops at the
// extension check here, before any database read.
func TestRenameNameLimitFollowsTheEngine(t *testing.T) {
	old := "old.txt"
	doc := &entity.Document{Name: &old, KbID: "kb-1"}
	cjk := strings.Repeat("文", 100) + ".pdf" // 104 characters, 304 bytes
	for _, c := range []struct {
		name string
		svc  *DocumentService
		want string
	}{
		{"fork engine refuses 304 bytes", &DocumentService{docEngine: &probelessQdrant{}}, "File name must be 255 bytes or less."},
		{"other engines take 104 characters", &DocumentService{}, "the extension of file can't be changed"},
	} {
		if _, err := c.svc.validateDocumentName(t.Context(), doc, cjk); err == nil || err.Error() != c.want {
			t.Errorf("%s: %v; want %q", c.name, err, c.want)
		}
	}
}
