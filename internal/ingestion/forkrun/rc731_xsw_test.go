package forkrun

import (
	"context"
	"reflect"
	"testing"

	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode/forkmodetest"
)

// V3 (RC-733): the chunk-level mirror follows the doc-level twin's gates: no
// fork profile is no call, a profile passes its row's vision generation.
func TestRC731V3_ChunkAvailabilityTakesTheProfileAndGeneration(t *testing.T) {
	forkmodetest.On(t)
	forkProfileDB(t)
	if err := dao.DB.Model(&entity.Knowledgebase{}).Where("id = ?", "kb1").Update("vision_generation", 17).Error; err != nil {
		t.Fatal(err)
	}
	server := &visionServer{}
	eng := visionEngine{purgeEngine: &purgeEngine{}, client: server.client(t)}
	ctx := context.Background()

	if err := SetVisionChunkAvailability(ctx, eng, "t1", "plain-kb", []string{"c1"}, 0); err != nil || len(server.requests()) != 0 {
		t.Fatalf("no profile: %v, requests %v; want nil and none", err, server.requests())
	}
	if err := SetVisionChunkAvailability(ctx, eng, "t1", "kb1", []string{"c1"}, 0); err != nil {
		t.Fatal(err)
	}
	want := []string{
		"GET /collections/ragflow_t1_kb1_g17_vision/exists", "POST /collections/ragflow_t1_kb1_g17_vision/points/payload",
		"GET /collections/ragflow_t1_vision/exists", "POST /collections/ragflow_t1_vision/points/payload",
	}
	if got := server.requests(); !reflect.DeepEqual(got, want) {
		t.Fatalf("requests %v; want %v", got, want)
	}
}

// V3b: each case makes every other precondition true (a profile row, an engine
// exposing its vision store), so only the one gate under test can stop the call.
func TestRC731V3b_NoCallOffForkModeOrWithoutADB(t *testing.T) {
	ctx := context.Background()
	t.Run("fork mode off", func(t *testing.T) {
		forkProfileDB(t)
		server := &visionServer{}
		eng := visionEngine{purgeEngine: &purgeEngine{}, client: server.client(t)}
		forkmodetest.Off(t)
		if err := SetVisionChunkAvailability(ctx, eng, "t1", "kb1", []string{"c1"}, 0); err != nil || len(server.requests()) != 0 {
			t.Fatalf("fork mode off: %v, requests %v; want nil and none", err, server.requests())
		}
	})
	t.Run("nil db", func(t *testing.T) {
		forkProfileDB(t)
		server := &visionServer{}
		eng := visionEngine{purgeEngine: &purgeEngine{}, client: server.client(t)}
		forkmodetest.On(t)
		dao.DB = nil // restored by forkProfileDB's cleanup
		if err := SetVisionChunkAvailability(ctx, eng, "t1", "kb1", []string{"c1"}, 0); err != nil || len(server.requests()) != 0 {
			t.Fatalf("nil db: %v, requests %v; want nil and none", err, server.requests())
		}
	})
}
