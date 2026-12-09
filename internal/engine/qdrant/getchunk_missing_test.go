package qdrant

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"strings"
	"testing"
)

// statusAnswer is one route's status and raw body.
type statusAnswer struct {
	status int
	body   string
}

// newStatusEngine answers each "METHOD /path" route with its statusAnswer.
func newStatusEngine(t *testing.T, routes map[string]statusAnswer) (*DocEngine, *[]string) {
	t.Helper()
	var calls []string
	c := fixtureClient(t, func(w http.ResponseWriter, r *http.Request) {
		route := r.Method + " " + r.URL.Path
		calls = append(calls, route)
		answer, ok := routes[route]
		if !ok {
			t.Errorf("unexpected request %s", route)
			w.WriteHeader(http.StatusInternalServerError)
			return
		}
		w.WriteHeader(answer.status)
		_, _ = w.Write([]byte(answer.body))
	})
	return NewDocEngine(c, func(context.Context, string) error { return nil }), &calls
}

const missingCollectionBody = "{\"status\":{\"error\":\"Not found: Collection `ragflow_t1` doesn't exist!\"},\"time\":0.0}"

// Invariant 204: the by-id read of a missing collection is "no chunk", decided
// by the 404 status alone; every other failure stays an error.
func TestGetChunkReadsAMissingCollectionAsNoChunk(t *testing.T) {
	for _, tc := range []struct {
		name string
		body string
	}{
		{"G1 Qdrant body", missingCollectionBody},
		{"G6 foreign body", "<html><body>404 Not Found</body></html>"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			e, calls := newStatusEngine(t, map[string]statusAnswer{
				"POST /collections/ragflow_t1/points": {http.StatusNotFound, tc.body},
			})
			got, err := e.GetChunk(context.Background(), textCollection, "c1", []string{"kb1"})
			if got != nil || err != nil {
				t.Fatalf("missing collection: %v %v", got, err)
			}
			if len(*calls) != 1 {
				t.Fatalf("requests = %v, want the one by-id read", *calls)
			}
		})
	}
}

// G2: a server error is returned, with the client's error text unchanged; the
// text holds no reply body.
func TestGetChunkReturnsOtherStatusErrors(t *testing.T) {
	e, _ := newStatusEngine(t, map[string]statusAnswer{
		"POST /collections/ragflow_t1/points": {http.StatusInternalServerError, "boom"},
	})
	got, err := e.GetChunk(context.Background(), textCollection, "c1", []string{"kb1"})
	if got != nil || err == nil {
		t.Fatalf("server error: %v %v", got, err)
	}
	if want := "qdrant POST /collections/ragflow_t1/points: HTTP 500 Internal Server Error"; err.Error() != want {
		t.Fatalf("error = %q, want %q", err.Error(), want)
	}
	if strings.Contains(err.Error(), "boom") {
		t.Fatalf("error %q carries the reply body", err.Error())
	}
	var status *StatusError
	if !errors.As(err, &status) || status.Status != http.StatusInternalServerError {
		t.Fatalf("error %T is not the status error", err)
	}
}

// G5: the mapping is local to GetChunk; a 404 on a write stays an error.
func TestA404OutsideGetChunkStaysAnError(t *testing.T) {
	exists, _ := json.Marshal(map[string]any{"status": "ok", "result": map[string]any{"exists": true}})
	e, _ := newStatusEngine(t, map[string]statusAnswer{
		"GET /collections/ragflow_t1/exists":          {http.StatusOK, string(exists)},
		"POST /collections/ragflow_t1/points/payload": {http.StatusNotFound, missingCollectionBody},
	})
	err := e.UpdateChunks(context.Background(), map[string]any{"id": []string{"c1"}}, map[string]any{"available_int": 0}, textCollection, "kb1")
	var status *StatusError
	if !errors.As(err, &status) || status.Status != http.StatusNotFound {
		t.Fatalf("UpdateChunks over a 404 = %v, want the status error", err)
	}
}
