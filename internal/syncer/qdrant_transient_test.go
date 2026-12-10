package syncer

import (
	"context"
	"fmt"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"syscall"
	"testing"

	"ragflow/internal/engine/qdrant"
)

type qdrantRoundTrip func(*http.Request) (*http.Response, error)

func (f qdrantRoundTrip) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }

type resetBody struct{}

func (resetBody) Read([]byte) (int, error) {
	return 0, &net.OpError{Op: "read", Net: "tcp", Err: os.NewSyscallError("read", syscall.ECONNRESET)}
}
func (resetBody) Close() error { return nil }

// D6 (U10 diff r1 F1): a stale-document delete that fails in the lab Qdrant
// client with a refused or reset connection, or a 408, keeps the transient
// retry class and budget. The error is the real client error, wrapped as
// deleteDocEngineData wraps it.
func TestQdrantDeleteFailuresStayTransient(t *testing.T) {
	closed := httptest.NewServer(http.NotFoundHandler())
	closedURL := closed.URL
	closed.Close()
	for _, tc := range []struct {
		name     string
		endpoint string
		rt       http.RoundTripper
	}{
		{"connection refused", closedURL, nil},
		{"reset on the read path", "http://qdrant.test", qdrantRoundTrip(func(r *http.Request) (*http.Response, error) {
			return &http.Response{StatusCode: 200, Header: http.Header{}, Body: resetBody{}, Request: r}, nil
		})},
		{"reset on the request path", "http://qdrant.test", qdrantRoundTrip(func(*http.Request) (*http.Response, error) {
			return nil, &net.OpError{Op: "read", Net: "tcp", Err: os.NewSyscallError("read", syscall.ECONNRESET)}
		})},
		{"408", "http://qdrant.test", qdrantRoundTrip(func(r *http.Request) (*http.Response, error) {
			w := httptest.NewRecorder()
			w.WriteHeader(http.StatusRequestTimeout)
			_, _ = w.WriteString(`{"status":{"error":"Timeout error: operation timed out"}}`)
			return w.Result(), nil
		})},
	} {
		t.Run(tc.name, func(t *testing.T) {
			client, err := qdrant.NewClient(tc.endpoint, &http.Client{Transport: tc.rt})
			if err != nil {
				t.Fatal(err)
			}
			_, delErr := qdrant.NewChunkStore(client).DeleteChunks(context.Background(), map[string]interface{}{"doc_id": "d1"}, "ragflow_t1", "ds1")
			if delErr == nil {
				t.Fatal("DeleteChunks succeeded, want the client error")
			}
			err = fmt.Errorf("delete chunks for document %s: %w", "d1", delErr)
			if got := taskErrorClass(err); got != taskErrorClassTransient {
				t.Fatalf("taskErrorClass(%q) = %q, want %q", err, got, taskErrorClassTransient)
			}
			if got := maxTaskRetries(err); got != maxTransientTaskRetries {
				t.Fatalf("maxTaskRetries(%q) = %d, want %d", err, got, maxTransientTaskRetries)
			}
		})
	}
}
