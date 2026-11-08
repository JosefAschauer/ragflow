package handler

import (
	"strings"
	"testing"
)

// TestUploadNameRefusalFollowsTheEngine pins the upload routes' name length
// rule: on the fork-profile engine the fork's 255 bytes (document_api.py
// FILE_NAME_LEN_LIMIT), elsewhere upstream's 255 characters (#22020).
func TestUploadNameRefusalFollowsTheEngine(t *testing.T) {
	cjk100 := strings.Repeat("文", 100) // 100 characters, 300 bytes
	ascii255 := strings.Repeat("a", 255)
	ascii256 := strings.Repeat("a", 256)
	for _, c := range []struct {
		name string
		fork bool
		in   string
		want string
	}{
		{"fork: 300 bytes refused", true, cjk100, "File name must be 255 bytes or less."},
		{"fork: 255 bytes pass", true, ascii255, ""},
		{"fork: 256 bytes refused", true, ascii256, "File name must be 255 bytes or less."},
		{"upstream: 100 characters pass", false, cjk100, ""},
		{"upstream: 256 characters refused", false, ascii256, "File name must be at most 255 characters."},
	} {
		h := &DocumentHandler{documentService: &fakeDocumentService{forkMode: c.fork}}
		if got := h.uploadNameRefusal(c.in); got != c.want {
			t.Errorf("%s: refusal %q; want %q", c.name, got, c.want)
		}
	}
}
