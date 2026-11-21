package document

import (
	"testing"

	"ragflow/internal/engine"
	"ragflow/internal/ingestion/knowledge_compile"
)

// presentQueue is a non-nil message queue the constructor never calls; it
// stands for the server's initialized queue.
type presentQueue struct{ engine.MessageQueue }

// TestNewDocumentServiceInstallsNoPublisher pins that constructing the service
// has no process-wide side effect: the knowledge_compile publisher is installed
// once by the server's main (cmd/ragflow_server.go) on the initialized database
// and queue, never by whichever constructor call happens to come first (that
// bound it to an arbitrary dao.DB, so one test's database leaked into others).
func TestNewDocumentServiceInstallsNoPublisher(t *testing.T) {
	prev := knowledge_compile.DefaultPublisher()
	t.Cleanup(func() { knowledge_compile.SetScheduler(prev) })
	knowledge_compile.SetScheduler(nil)
	// With a database and a queue present, as in a running server (review r1
	// F2): a constructor that installs only when both exist must fail here too.
	prevQueue := engine.GetMessageQueueEngine()
	t.Cleanup(func() { engine.SetMessageQueueEngine(prevQueue) })
	engine.SetMessageQueueEngine(presentQueue{})

	pushServiceDB(t, setupServiceTestDB(t))
	NewDocumentService()

	if got := knowledge_compile.DefaultPublisher(); got != nil {
		t.Fatalf("NewDocumentService installed a knowledge_compile publisher (%T)", got)
	}
}
