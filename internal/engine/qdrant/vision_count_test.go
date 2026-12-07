package qdrant

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"reflect"
	"strings"
	"testing"
)

const (
	countTenant = "0123456789abcdef0123456789abcdef"
	countKB     = "fedcba9876543210fedcba9876543210"
)

// B17 (P-RC267 U7, R1): CountVisionPoints is one exact count, the whole
// per-dataset collection unfiltered and the legacy collection by kb_id; a 404
// is 0, any other failure is an error; a name the codec does not parse or a
// dataset id that does not fit the name's kind sends no request.
func TestCountVisionPointsWire(t *testing.T) {
	perDataset, err := VisionName(countTenant, countKB, 3)
	if err != nil {
		t.Fatal(err)
	}
	legacy := LegacyVisionName(countTenant)
	for name, c := range map[string]struct {
		collection, datasetID string
		status                int
		answer                string
		wantBody              string
		want                  int
		wantErr               string
	}{
		"per dataset, whole collection": {collection: perDataset, status: 200, answer: `{"status":"ok","result":{"count":7}}`,
			wantBody: `{"exact":true}`, want: 7},
		"legacy, filtered by kb_id": {collection: legacy, datasetID: countKB, status: 200, answer: `{"status":"ok","result":{"count":2}}`,
			wantBody: `{"exact":true,"filter":{"must":[{"key":"kb_id","match":{"value":"` + countKB + `"}}]}}`, want: 2},
		"absent is 0": {collection: perDataset, status: 404, answer: `{"status":{"error":"Not found: Collection doesn't exist!"}}`,
			wantBody: `{"exact":true}`, want: 0},
		"a server error is an error": {collection: perDataset, status: 500, answer: `{"status":{"error":"boom"}}`,
			wantBody: `{"exact":true}`, wantErr: "HTTP 500"},
		"an answer without a count is an error": {collection: legacy, datasetID: countKB, status: 200, answer: `{"status":"ok","result":{}}`,
			wantBody: `{"exact":true,"filter":{"must":[{"key":"kb_id","match":{"value":"` + countKB + `"}}]}}`, wantErr: "has no count"},
	} {
		t.Run(name, func(t *testing.T) {
			var bodies []string
			client := fixtureClient(t, func(w http.ResponseWriter, r *http.Request) {
				if r.Method != http.MethodPost || r.URL.Path != "/collections/"+c.collection+"/points/count" {
					t.Fatalf("request %s %s", r.Method, r.URL)
				}
				var body any
				if err := json.NewDecoder(r.Body).Decode(&body); err != nil {
					t.Fatal(err)
				}
				text, _ := json.Marshal(body)
				bodies = append(bodies, string(text))
				w.WriteHeader(c.status)
				_, _ = w.Write([]byte(c.answer))
			})
			n, err := client.CountVisionPoints(context.Background(), c.collection, c.datasetID)
			if !reflect.DeepEqual(bodies, []string{c.wantBody}) {
				t.Fatalf("bodies = %v, want [%s]", bodies, c.wantBody)
			}
			if c.wantErr != "" {
				if err == nil || !strings.Contains(err.Error(), c.wantErr) || n != 0 {
					t.Fatalf("count = %d, %v; want an error containing %q", n, err, c.wantErr)
				}
				return
			}
			if err != nil || n != c.want {
				t.Fatalf("count = %d, %v; want %d", n, err, c.want)
			}
		})
	}
}

func TestCountVisionPointsRefusesBeforeAnyRequest(t *testing.T) {
	perDataset, err := VisionName(countTenant, countKB, 0)
	if err != nil {
		t.Fatal(err)
	}
	legacy := LegacyVisionName(countTenant)
	unparsed, err := VisionName("tenant-1", "kb-f", 0)
	if err != nil {
		t.Fatal(err)
	}
	requests := 0
	c := fixtureClient(t, func(w http.ResponseWriter, _ *http.Request) {
		requests++
		respond(w, map[string]any{"count": 1})
	})
	for name, in := range map[string]struct {
		collection, datasetID string
		scope                 bool
	}{
		"not a vision name":                 {collection: "ragflow_" + countTenant},
		"ids the codec does not parse":      {collection: unparsed},
		"legacy without a dataset id":       {collection: legacy, scope: true},
		"per dataset with a dataset id":     {collection: perDataset, datasetID: countKB, scope: true},
		"per dataset of another generation": {collection: perDataset + "x"},
	} {
		n, err := c.CountVisionPoints(context.Background(), in.collection, in.datasetID)
		if err == nil || n != 0 || (in.scope && !errors.Is(err, ErrScope)) || (!in.scope && !errors.Is(err, ErrVisionName)) {
			t.Errorf("%s: count = %d, %v", name, n, err)
		}
	}
	if requests != 0 {
		t.Fatalf("%d requests sent", requests)
	}
}
