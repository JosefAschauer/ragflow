package qdrant

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"testing"

	"ragflow/internal/engine/types"
)

// RC-731 (X-SW): the maps SwitchChunks sends reach the bounded engine, and the
// chunk-level vision mirror writes the vision collections. The switch maps are
// the one golden testdata/rc731_switch_maps.json that the router pin (S9) and
// the service pin (W1) read too.

type switchMaps struct {
	Condition map[string]any `json:"condition"`
	Value     map[string]any `json:"value"`
}

func loadSwitchGolden(t *testing.T) (switchOff, revertOn switchMaps) {
	t.Helper()
	raw, err := os.ReadFile("testdata/rc731_switch_maps.json")
	if err != nil {
		t.Fatal(err)
	}
	var golden struct {
		Switch switchMaps `json:"switch"`
		Revert switchMaps `json:"revert"`
	}
	if err := json.Unmarshal(raw, &golden); err != nil {
		t.Fatal(err)
	}
	return golden.Switch, golden.Revert
}

func idAny(ids ...string) map[string]any {
	return map[string]any{"key": "id", "match": map[string]any{"any": ids}}
}

func docMatch(doc string) map[string]any {
	return map[string]any{"key": "doc_id", "match": map[string]any{"value": doc}}
}

// updateWire runs one UpdateChunks against a text collection that exists and
// answers the payload write.
func updateWire(t *testing.T, condition, value map[string]any) ([]wireCall, error) {
	t.Helper()
	e, f := newWireEngine(t, map[string]func(wireCall) any{
		"GET /collections/ragflow_t1/exists":          exists(true),
		"POST /collections/ragflow_t1/points/payload": completed,
	})
	err := e.UpdateChunks(context.Background(), condition, value, textCollection, "kb1")
	return f.only("POST /collections/ragflow_t1/points/payload"), err
}

func assertOneSwitchWrite(t *testing.T, label string, writes []wireCall, available int, filterTail ...any) {
	t.Helper()
	if len(writes) != 1 || writes[0].Query != "wait=true" {
		t.Fatalf("%s: want one waited payload write, got %+v", label, writes)
	}
	assertJSON(t, label+" body", writes[0].Body, map[string]any{
		"payload": map[string]any{"available_int": available},
		"filter":  map[string]any{"must": append([]any{kbCond("kb1")}, filterTail...)},
	})
}

func TestRC731S1_SwitchMapsReachTheBoundedEngine(t *testing.T) {
	switchOff, _ := loadSwitchGolden(t)
	writes, err := updateWire(t, switchOff.Condition, switchOff.Value)
	if err != nil {
		t.Fatalf("the switch maps: %v", err)
	}
	assertOneSwitchWrite(t, "switch", writes, 0, docMatch("d1"), idAny("c1"))
}

func TestRC731S2_RevertMapsReachTheBoundedEngine(t *testing.T) {
	_, revertOn := loadSwitchGolden(t)
	writes, err := updateWire(t, revertOn.Condition, revertOn.Value)
	if err != nil {
		t.Fatalf("the revert maps: %v", err)
	}
	assertOneSwitchWrite(t, "revert", writes, 1, docMatch("d1"), idAny("c1"))
}

// refusedUpdate asserts one availability-shaped update is refused before any
// request.
func refusedUpdate(t *testing.T, label string, condition, value map[string]any) {
	t.Helper()
	e, f := newWireEngine(t, map[string]func(wireCall) any{
		"GET /collections/ragflow_t1/exists":          exists(true),
		"POST /collections/ragflow_t1/points/payload": completed,
	})
	if err := e.UpdateChunks(context.Background(), condition, value, textCollection, "kb1"); !errors.Is(err, ErrUnsupported) {
		t.Errorf("%s: want ErrUnsupported, got %v", label, err)
	}
	if len(f.calls) != 0 {
		t.Errorf("%s: the refusal reached HTTP: %v", label, f.routesCalled())
	}
}

// S3 differs from the accepted shape only by the value id.
func TestRC731S3_ValueIDMustEqualTheConditionID(t *testing.T) {
	refusedUpdate(t, "value id differs", map[string]any{"id": "c1", "doc_id": "d1"}, map[string]any{"id": "c2", "available_int": 0})
}

// S4 differs from the accepted shape only by one more value key.
func TestRC731S4_AnyOtherValueKeyIsRefused(t *testing.T) {
	refusedUpdate(t, "extra value key", map[string]any{"id": "c1", "doc_id": "d1"},
		map[string]any{"id": "c1", "available_int": 0, "content_with_weight": "x"})
	refusedUpdate(t, "extra value key without id", map[string]any{"id": []string{"c1"}},
		map[string]any{"available_int": 0, "content_with_weight": "x"})
}

// S5 differs from the accepted shape only by the list condition id.
func TestRC731S5_ValueIDWithAListConditionIsRefused(t *testing.T) {
	refusedUpdate(t, "list condition", map[string]any{"id": []string{"c1"}}, map[string]any{"id": "c1", "available_int": 0})
	refusedUpdate(t, "list condition with doc", map[string]any{"id": []string{"c1"}, "doc_id": "d1"}, map[string]any{"id": "c1", "available_int": 0})
}

// S6: each case is refused by its empty or blank selector alone.
func TestRC731S6_EmptySelectorsAreRefused(t *testing.T) {
	value := map[string]any{"available_int": 0}
	refusedUpdate(t, "empty doc_id", map[string]any{"id": "c1", "doc_id": ""}, value)
	refusedUpdate(t, "empty id", map[string]any{"id": "", "doc_id": "d1"}, value)
	refusedUpdate(t, "blank id", map[string]any{"id": " ", "doc_id": "d1"}, value)
	refusedUpdate(t, "blank doc_id", map[string]any{"id": "c1", "doc_id": " "}, value)
}

// S7: the scalar id is an availability shape only.
func TestRC731S7_ScalarIDStaysRefusedForDeleteAndSearch(t *testing.T) {
	e, f := newWireEngine(t, nil)
	ctx := context.Background()
	for _, condition := range []map[string]any{{"id": "c1"}, {"id": "c1", "doc_id": "docA"}} {
		if _, err := e.DeleteChunks(ctx, condition, textCollection, "kb1"); !errors.Is(err, ErrUnsupported) {
			t.Errorf("delete %v: want ErrUnsupported, got %v", condition, err)
		}
	}
	req := &types.SearchRequest{IndexNames: []string{textCollection}, KbIDs: []string{"kb1"}, Limit: 10, SelectFields: []string{"id"}, Filter: map[string]any{"id": "c1"}}
	if _, err := e.Search(ctx, req); !errors.Is(err, ErrUnsupported) {
		t.Errorf("search: want ErrUnsupported, got %v", err)
	}
	if len(f.calls) != 0 {
		t.Errorf("a refusal reached HTTP: %v", f.routesCalled())
	}
}

// S8: the shapes that were accepted before keep their request bodies.
func TestRC731S8_ExistingShapesKeepTheirBodies(t *testing.T) {
	writes, err := updateWire(t, map[string]any{"id": []string{"c1", "c2"}}, map[string]any{"available_int": 0})
	if err != nil {
		t.Fatal(err)
	}
	assertOneSwitchWrite(t, "id list", writes, 0, idAny("c1", "c2"))
	writes, err = updateWire(t, map[string]any{"doc_id": "d1", "kb_id": "kb1"}, map[string]any{"available_int": 1})
	if err != nil {
		t.Fatal(err)
	}
	assertOneSwitchWrite(t, "document", writes, 1, docMatch("d1"))

	e, f := newWireEngine(t, map[string]func(wireCall) any{
		"GET /collections/ragflow_t1/exists":         exists(true),
		"POST /collections/ragflow_t1/points/scroll": chunkScroll([]any{point(11, map[string]any{"id": "c1", "kb_id": "kb1", "doc_id": "d1"})}, nil),
		"POST /collections/ragflow_t1/points/delete": completed,
	})
	if n, err := e.DeleteChunks(context.Background(), map[string]any{"id": []string{"c1"}, "doc_id": "d1"}, textCollection, "kb1"); err != nil || n != 1 {
		t.Fatalf("delete n=%d err=%v", n, err)
	}
	deletes := f.only("POST /collections/ragflow_t1/points/delete")
	if len(deletes) != 1 {
		t.Fatalf("deletes %+v", deletes)
	}
	assertJSON(t, "delete filter", deletes[0].Body["filter"], map[string]any{"must": []any{
		kbCond("kb1"), docMatch("d1"),
		map[string]any{"must": []any{map[string]any{"has_id": []any{11}}, idAny("c1")}},
	}})
}

// S10: the side shapes the relaxation admits are defined and pinned.
func TestRC731S10_SideShapesAreAccepted(t *testing.T) {
	writes, err := updateWire(t, map[string]any{"id": []string{"a", "b"}, "doc_id": "d"}, map[string]any{"available_int": 0})
	if err != nil {
		t.Fatalf("id list with doc_id: %v", err)
	}
	assertOneSwitchWrite(t, "id list with doc_id", writes, 0, docMatch("d"), idAny("a", "b"))
	writes, err = updateWire(t, map[string]any{"id": "c"}, map[string]any{"available_int": 1})
	if err != nil {
		t.Fatalf("scalar id alone: %v", err)
	}
	assertOneSwitchWrite(t, "scalar id alone", writes, 1, idAny("c"))
}

// V1 and V2 drive the chunk-level vision mirror over the wire.
const (
	visionDataset = "ragflow_t1_kb1_vision"
	visionLegacy  = "ragflow_t1_vision"
)

func visionClientOver(t *testing.T, routes map[string]func(wireCall) any) (*Client, *wireFake) {
	t.Helper()
	e, f := newWireEngine(t, routes)
	return e.client, f
}

func TestRC731V1_ChunkAvailabilityWritesBothCollections(t *testing.T) {
	c, f := visionClientOver(t, map[string]func(wireCall) any{
		"GET /collections/" + visionDataset + "/exists":          exists(true),
		"GET /collections/" + visionLegacy + "/exists":           exists(true),
		"POST /collections/" + visionDataset + "/points/payload": completed,
		"POST /collections/" + visionLegacy + "/points/payload":  completed,
	})
	if err := c.SetVisionChunkAvailability(context.Background(), "t1", "kb1", 0, []string{"c1", "c2"}, 0); err != nil {
		t.Fatal(err)
	}
	anyChunks := map[string]any{"key": "source_chunk_ids_kwd", "match": map[string]any{"any": []string{"c1", "c2"}}}
	for collection, must := range map[string][]any{
		visionDataset: {kbCond("kb1"), anyChunks},
		visionLegacy:  {anyChunks},
	} {
		writes := f.only("POST /collections/" + collection + "/points/payload")
		if len(writes) != 1 || writes[0].Query != "wait=true" {
			t.Fatalf("%s: want one waited write, got %+v", collection, writes)
		}
		assertJSON(t, collection, writes[0].Body, map[string]any{
			"payload": map[string]any{"available_int": 0},
			"filter":  map[string]any{"must": must},
		})
	}
}

func TestRC731V2_ChunkAvailabilityEdges(t *testing.T) {
	ctx := context.Background()
	anyOf := func(ids ...string) map[string]any {
		return map[string]any{"key": "source_chunk_ids_kwd", "match": map[string]any{"any": ids}}
	}
	t.Run("per-dataset collection missing", func(t *testing.T) {
		c, f := visionClientOver(t, map[string]func(wireCall) any{
			"GET /collections/" + visionDataset + "/exists":         exists(false),
			"GET /collections/" + visionLegacy + "/exists":          exists(true),
			"POST /collections/" + visionLegacy + "/points/payload": completed,
		})
		if err := c.SetVisionChunkAvailability(ctx, "t1", "kb1", 0, []string{"c1"}, 1); err != nil {
			t.Fatal(err)
		}
		if got := len(f.only("POST /collections/" + visionLegacy + "/points/payload")); got != 1 {
			t.Fatalf("legacy writes %d, want 1", got)
		}
		if got := len(f.only("POST /collections/" + visionDataset + "/points/payload")); got != 0 {
			t.Fatalf("per-dataset writes %d, want 0", got)
		}
	})
	t.Run("legacy collection missing", func(t *testing.T) {
		c, f := visionClientOver(t, map[string]func(wireCall) any{
			"GET /collections/" + visionDataset + "/exists":          exists(true),
			"GET /collections/" + visionLegacy + "/exists":           exists(false),
			"POST /collections/" + visionDataset + "/points/payload": completed,
		})
		if err := c.SetVisionChunkAvailability(ctx, "t1", "kb1", 0, []string{"c1"}, 1); err != nil {
			t.Fatal(err)
		}
		if got := len(f.only("POST /collections/" + visionDataset + "/points/payload")); got != 1 {
			t.Fatalf("per-dataset writes %d, want 1", got)
		}
	})
	t.Run("empty ids send nothing", func(t *testing.T) {
		c, f := visionClientOver(t, nil)
		if err := c.SetVisionChunkAvailability(ctx, "t1", "kb1", 0, nil, 1); err != nil {
			t.Fatal(err)
		}
		if len(f.calls) != 0 {
			t.Fatalf("empty ids reached HTTP: %v", f.routesCalled())
		}
	})
	t.Run("availability outside 0 and 1", func(t *testing.T) {
		c, f := visionClientOver(t, nil)
		if err := c.SetVisionChunkAvailability(ctx, "t1", "kb1", 0, []string{"c1"}, 2); err == nil {
			t.Fatal("available=2 must be an error")
		}
		if len(f.calls) != 0 {
			t.Fatalf("a bad availability reached HTTP: %v", f.routesCalled())
		}
	})
	t.Run("duplicate ids are sent once in order", func(t *testing.T) {
		c, f := visionClientOver(t, map[string]func(wireCall) any{
			"GET /collections/" + visionDataset + "/exists":          exists(true),
			"GET /collections/" + visionLegacy + "/exists":           exists(true),
			"POST /collections/" + visionDataset + "/points/payload": completed,
			"POST /collections/" + visionLegacy + "/points/payload":  completed,
		})
		if err := c.SetVisionChunkAvailability(ctx, "t1", "kb1", 0, []string{"b", "a", "b", "a", "c"}, 1); err != nil {
			t.Fatal(err)
		}
		writes := f.only("POST /collections/" + visionDataset + "/points/payload")
		if len(writes) != 1 {
			t.Fatalf("writes %+v", writes)
		}
		assertJSON(t, "ids", writes[0].Body["filter"], map[string]any{"must": []any{kbCond("kb1"), anyOf("b", "a", "c")}})
	})
}
