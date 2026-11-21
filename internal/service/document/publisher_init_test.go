package document

import (
	"testing"

	"ragflow/internal/ingestion/knowledge_compile"
)

// TestNewDocumentServiceInstallsNoPublisher pins that constructing the service
// has no process-wide side effect: the knowledge_compile publisher is installed
// once by the server's main (cmd/ragflow_server.go) on the initialized database
// and queue, never by whichever constructor call happens to come first (that
// bound it to an arbitrary dao.DB, so one test's database leaked into others).
func TestNewDocumentServiceInstallsNoPublisher(t *testing.T) {
	prev := knowledge_compile.DefaultPublisher()
	t.Cleanup(func() { knowledge_compile.SetScheduler(prev) })
	knowledge_compile.SetScheduler(nil)

	pushServiceDB(t, setupServiceTestDB(t))
	NewDocumentService()

	if got := knowledge_compile.DefaultPublisher(); got != nil {
		t.Fatalf("NewDocumentService installed a knowledge_compile publisher (%T)", got)
	}
}
