package handler

import (
	"context"
	"errors"
	"strings"
	"testing"
)

// TestUploadNameRefusalFollowsTheDataset pins the upload routes' name length
// rule (D1h): a fork dataset takes the fork's 255 bytes (document_api.py
// FILE_NAME_LEN_LIMIT), any other dataset upstream's 255 characters (#22020),
// decided per dataset; a failed kind read is an error, not a rule.
func TestUploadNameRefusalFollowsTheDataset(t *testing.T) {
	cjk100 := strings.Repeat("文", 100) // 100 characters, 300 bytes
	ascii255 := strings.Repeat("a", 255)
	ascii256 := strings.Repeat("a", 256)
	fake := &fakeDocumentService{forkDatasets: map[string]bool{"kb-fork": true}}
	h := &DocumentHandler{documentService: fake}
	for _, c := range []struct {
		name, dataset, in, want string
	}{
		{"fork: 300 bytes refused", "kb-fork", cjk100, "File name must be 255 bytes or less."},
		{"fork: 255 bytes pass", "kb-fork", ascii255, ""},
		{"fork: 256 bytes refused", "kb-fork", ascii256, "File name must be 255 bytes or less."},
		{"upstream: 100 characters pass", "kb-up", cjk100, ""},
		{"upstream: 255 characters pass", "kb-up", ascii255, ""},
		{"upstream: 256 characters refused", "kb-up", ascii256, "File name must be at most 255 characters."},
	} {
		got, err := h.uploadNameRefusal(context.Background(), c.dataset, c.in)
		if err != nil || got != c.want {
			t.Errorf("%s: refusal %q, %v; want %q", c.name, got, err, c.want)
		}
	}
	broken := errors.New("profile read failed")
	h = &DocumentHandler{documentService: &erroringForkDocumentService{fakeDocumentService: fake, err: broken}}
	if _, err := h.uploadNameRefusal(context.Background(), "kb-up", "a"); !errors.Is(err, broken) {
		t.Errorf("read error = %v; want it returned", err)
	}
}

type erroringForkDocumentService struct {
	*fakeDocumentService
	err error
}

func (e *erroringForkDocumentService) ForkDataset(context.Context, string) (bool, error) {
	return false, e.err
}
