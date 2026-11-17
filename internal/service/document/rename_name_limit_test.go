package document

import (
	"strings"
	"testing"

	"ragflow/internal/entity"
	"ragflow/internal/forkmode"
)

// TestRenameNameLimitFollowsTheEngine pins the document rename's length rule
// (PUT /documents/:id and the dataset-document PATCH): in fork mode the
// fork's 255 bytes (validation_utils.py; the sidecar refuses a longer source
// name at every later parse), elsewhere upstream's 255 characters (#22020).
// A name that passes the length check stops at the extension check here,
// before any database read.
func TestRenameNameLimitFollowsTheEngine(t *testing.T) {
	old := "old.txt"
	doc := &entity.Document{Name: &old, KbID: "kb-1"}
	cjk := strings.Repeat("文", 100) + ".pdf" // 104 characters, 304 bytes
	for _, c := range []struct {
		name string
		fork bool
		svc  *DocumentService
		want string
	}{
		{"fork mode refuses 304 bytes", true, &DocumentService{docEngine: &probelessQdrant{}}, "File name must be 255 bytes or less."},
		{"fork mode off takes 104 characters", false, &DocumentService{}, "the extension of file can't be changed"},
	} {
		restore := forkmode.Set(c.fork)
		_, err := c.svc.validateDocumentName(t.Context(), doc, cjk)
		restore()
		if err == nil || err.Error() != c.want {
			t.Errorf("%s: %v; want %q", c.name, err, c.want)
		}
	}
}
