//go:build integration

package engine

import (
	"fmt"
	"net"
	"net/http"
	"net/url"
	"time"

	"ragflow/internal/engine/qdrant"

	"gorm.io/gorm"
)

// NewQdrantEngineForIntegration builds the lab's qdrant engine exactly as the
// server does (newQdrantEngine: the bounded engine, the upstream chunk store
// and the router in front of both) on a lab Qdrant endpoint, with db as the
// database the fork-profile predicate and the knowledgebase-row check read.
// It exists for the integration tier of packages that drive the engine through
// their own code (knowledge_compile, datasetartifact) and cannot reach the
// unexported constructor; it is compiled only with the integration tag.
//
// The endpoint must be a literal private IPv4 address on port 6333: on the
// lab host localhost:6333 is production's Qdrant.
func NewQdrantEngineForIntegration(endpoint string, db func() *gorm.DB) (DocEngine, error) {
	return NewQdrantEngineForIntegrationFenced(endpoint, db, nil)
}

// NewQdrantEngineForIntegrationFenced is NewQdrantEngineForIntegration with fence
// as the bounded engine's text-write fence, so a test can plant and delete the
// fork store's text rows through the router. A nil fence refuses every text
// write; the endpoint rules are the same.
func NewQdrantEngineForIntegrationFenced(endpoint string, db func() *gorm.DB, fence qdrant.TextWriteFence) (DocEngine, error) {
	u, err := url.Parse(endpoint)
	if err != nil || u.Scheme != "http" || u.Port() != "6333" || (u.Path != "" && u.Path != "/") {
		return nil, fmt.Errorf("refusing qdrant endpoint %q", endpoint)
	}
	ip := net.ParseIP(u.Hostname())
	if ip == nil || ip.To4() == nil || ip.IsLoopback() || !ip.IsPrivate() {
		return nil, fmt.Errorf("refusing qdrant endpoint %q: not a private IPv4 container address", endpoint)
	}
	client, err := qdrant.NewClient(endpoint, &http.Client{Timeout: 30 * time.Second})
	if err != nil {
		return nil, err
	}
	// With no fence the bounded engine refuses every text write: the tests
	// that write only upstream datasets pass none.
	router := newQdrantEngine(client, fence)
	router.db = db
	return router, nil
}

// InstallForIntegration makes eng the process document engine (Get and
// GetEngineType) until the returned restore runs.
func InstallForIntegration(eng DocEngine) (restore func()) {
	previous, previousType := globalEngine, engineType
	globalEngine, engineType = eng, eng.GetType()
	return func() { globalEngine, engineType = previous, previousType }
}
