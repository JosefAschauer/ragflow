package qdrant_test

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"

	"ragflow/internal/engine/qdrant"
	"ragflow/internal/forksettings"
)

// P-RC267 U8 (design §6 "Home of the state strings"): the strict reader's two
// non-mode answers are forksettings' exported constants, which the converge
// rule and its golden compare against.
func TestVisionQuantizationStateNamesAreForksettingsConstants(t *testing.T) {
	vector := func(quant any) map[string]any {
		v := map[string]any{"size": 128, "distance": "Cosine", "on_disk": true}
		if quant != nil {
			v["quantization_config"] = quant
		}
		return v
	}
	int8 := map[string]any{"scalar": map[string]any{"type": "int8"}}
	for want, config := range map[string]map[string]any{
		forksettings.VisionStateMismatch: {"params": map[string]any{"vectors": map[string]any{
			qdrant.VisionDenseVector: vector(int8), qdrant.VisionLateVector: vector(map[string]any{"product": map[string]any{}})}}},
		forksettings.VisionStateUnknownCollectionLevel: {"params": map[string]any{"vectors": map[string]any{
			qdrant.VisionDenseVector: vector(nil), qdrant.VisionLateVector: vector(nil)}}, "quantization_config": int8},
	} {
		server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
			_ = json.NewEncoder(w).Encode(map[string]any{"status": "ok", "result": map[string]any{"config": config}})
		}))
		client, err := qdrant.NewClient(server.URL, nil)
		if err != nil {
			t.Fatal(err)
		}
		name, _ := qdrant.VisionName("0123456789abcdef0123456789abcdef", "fedcba9876543210fedcba9876543210", 0)
		state, exists, err := client.VisionQuantizationState(context.Background(), name)
		server.Close()
		if err != nil || !exists || state != want {
			t.Fatalf("state = %q exists = %v err = %v, want %q", state, exists, err, want)
		}
	}
}
