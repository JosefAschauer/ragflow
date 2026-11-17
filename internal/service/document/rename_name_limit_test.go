package document

import (
	"strings"
	"testing"

	"ragflow/internal/entity"
	"ragflow/internal/forkmode/forkmodetest"
)

// TestRenameNameLimitFollowsTheDataset pins validateDocumentName's length
// rule per dataset (D1j): a fork dataset takes the fork's 255 bytes, a
// dataset without a fork profile upstream's 255 characters (its next check,
// the extension, answers), both in fork mode.
func TestRenameNameLimitFollowsTheDataset(t *testing.T) {
	f := newReparseFixture(t)
	f.forkDataset("kb-1")
	forkmodetest.On(t)
	old := "old.txt"
	cjk := strings.Repeat("文", 100) + ".pdf" // 104 characters, 304 bytes
	for _, c := range []struct{ name, dataset, want string }{
		{"fork dataset refuses 304 bytes", "kb-1", "File name must be 255 bytes or less."},
		{"upstream dataset takes 104 characters", "kb-up", "the extension of file can't be changed"},
	} {
		doc := &entity.Document{Name: &old, KbID: c.dataset}
		_, err := (&DocumentService{}).validateDocumentName(t.Context(), doc, cjk)
		if err == nil || err.Error() != c.want {
			t.Errorf("%s: %v; want %q", c.name, err, c.want)
		}
	}
}
