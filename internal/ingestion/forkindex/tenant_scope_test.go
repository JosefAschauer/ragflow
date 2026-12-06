package forkindex

import (
	"net/http"
	"testing"

	"ragflow/internal/engine/qdrant"
)

// TestNewRefusesAnAttemptWithoutItsTenant pins the tenant the vision names
// come from: an attempt without TenantID, or with a tenant whose text
// collection is not Collection, is refused before any name is derived.
func TestNewRefusesAnAttemptWithoutItsTenant(t *testing.T) {
	for name, a := range map[string]Attempt{
		"no tenant":    {Collection: testCollection, KBID: "kb1", DocID: "doc1", TaskID: "t"},
		"other tenant": {TenantID: "tenant2", Collection: testCollection, KBID: "kb1", DocID: "doc1", TaskID: "t"},
	} {
		if _, err := New(a, "http://127.0.0.1:1", http.DefaultClient, nil, nil, nil, nil); err == nil {
			t.Fatalf("%s: attempt admitted", name)
		}
	}
	if _, err := New(Attempt{TenantID: testTenant, Collection: testCollection, KBID: "kb1", DocID: "doc1", TaskID: "t"},
		"http://127.0.0.1:1", http.DefaultClient, nil, nil, nil, nil); err != nil {
		t.Fatal(err)
	}
}

// TestVisionAttemptAdmitsTheGenerationZeroName pins the vision gate on the
// codec: the dataset's generation-0 name is admitted, its generation-1 name
// is not.
func TestVisionAttemptAdmitsTheGenerationZeroName(t *testing.T) {
	g1, err := qdrant.VisionName(testTenant, "kb1", 1)
	if err != nil {
		t.Fatal(err)
	}
	a := visionAttempt("none")
	a.VisionCollection = g1
	if _, err := New(a, "http://127.0.0.1:1", http.DefaultClient, nil, nil, nil, nil); err == nil {
		t.Fatal("a generation-1 vision collection admitted")
	}
	if _, err := New(visionAttempt("none"), "http://127.0.0.1:1", http.DefaultClient, nil, nil, nil, nil); err != nil {
		t.Fatalf("the generation-0 vision collection refused: %v", err)
	}
}
