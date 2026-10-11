package forkrun

import (
	"strings"
	"testing"

	"ragflow/internal/entity"
)

// TestAdmitDocumentAsNeedsAConfiguration pins that the would-be admission
// never falls back to the stored row: without a configuration it fails by
// name before the admission runs.
func TestAdmitDocumentAsNeedsAConfiguration(t *testing.T) {
	kb, tenant, doc := &entity.Knowledgebase{ID: "kb-1"}, &entity.Tenant{ID: "tenant-1"}, &entity.Document{ID: "doc-1", KbID: "kb-1"}
	_, err := AdmitDocumentAs(t.Context(), kb, tenant, doc, nil)
	if err == nil || !strings.Contains(err.Error(), "got no configuration") {
		t.Fatalf("AdmitDocumentAs(nil) = %v; want the named failure", err)
	}
}
