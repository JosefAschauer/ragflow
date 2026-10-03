package task

import (
	"bytes"
	"context"
	"encoding/base64"
	"encoding/json"
	"errors"
	"reflect"
	"testing"
	"time"

	"ragflow/internal/visioncanonical"
)

func forkResult(chunks ...string) *visioncanonical.Result {
	raw := make([]json.RawMessage, len(chunks))
	for i, c := range chunks {
		raw[i] = json.RawMessage(c)
	}
	return &visioncanonical.Result{
		Scope:  visioncanonical.Scope{TenantID: "tenant-1", KBID: "kb-1", DocID: "doc-1", Generation: "1"},
		Chunks: raw,
		Objects: []visioncanonical.Object{{Bucket: "kb-1", Key: "89ec.jpg",
			BytesB64: base64.StdEncoding.EncodeToString([]byte("jpeg"))}},
	}
}

const forkChunk = `{"id":"89ec5e71634ee480","doc_id":"doc-1","kb_id":"kb-1","content_with_weight":"\nfull","position_int":[[1,30,157,40,51]],"page_num_int":[1],"img_id":"kb-1-89ec.jpg","create_time":"2026-10-02 01:02:03","create_timestamp_flt":1790902923.5000,"source_blocks_json":"[{\"exact\":true}]"}`

type forkStageRecorder struct {
	events   []string
	inserted [][]map[string]any
	deleted  map[string]any
	puts     map[string][]byte
}

func newForkStage(t *testing.T, rec *forkStageRecorder, insertErr error) *PipelineExecutor {
	t.Helper()
	rec.puts = map[string][]byte{}
	return mustNewPipelineExecutor(t, makeTaskCtx(), "flow-1", 0).
		WithObjectPutFunc(func(_ context.Context, bucket, key string, data []byte) error {
			rec.events = append(rec.events, "put")
			rec.puts[bucket+"/"+key] = data
			return nil
		}).
		WithInsertFunc(func(_ context.Context, chunks []map[string]any, _, _ string) ([]string, error) {
			rec.events = append(rec.events, "insert")
			rec.inserted = append(rec.inserted, chunks)
			return nil, insertErr
		}).
		WithDeleteChunksFunc(func(_ context.Context, condition map[string]any, _, _ string) (int64, error) {
			rec.deleted = condition
			return 0, nil
		})
}

func TestApplyForkCanonicalWritesRowsUnchangedAfterObjects(t *testing.T) {
	rec := &forkStageRecorder{}
	res, err := newForkStage(t, rec, nil).ApplyForkCanonical(t.Context(), forkResult(forkChunk), time.Now())
	if err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(rec.events, []string{"put", "insert"}) {
		t.Fatalf("events = %v, want objects stored before rows", rec.events)
	}
	if string(rec.puts["kb-1/89ec.jpg"]) != "jpeg" {
		t.Fatalf("stored object = %q", rec.puts["kb-1/89ec.jpg"])
	}
	got, _ := json.Marshal(rec.inserted[0][0])
	var want, have bytes.Buffer
	_ = json.Compact(&want, []byte(forkChunk))
	_ = json.Compact(&have, got)
	var wantMap, haveMap map[string]json.RawMessage
	_ = json.Unmarshal(want.Bytes(), &wantMap)
	_ = json.Unmarshal(have.Bytes(), &haveMap)
	if !reflect.DeepEqual(wantMap, haveMap) {
		t.Fatalf("row changed:\n got %s\nwant %s", have.String(), want.String())
	}
	if string(haveMap["create_timestamp_flt"]) != "1790902923.5000" {
		t.Fatalf("number spelling changed: %s", haveMap["create_timestamp_flt"])
	}
	if res.ChunkCount != 1 || res.Metadata != nil || res.DocName != "test-doc.pdf" {
		t.Fatalf("result = %+v", res)
	}
}

func TestApplyForkCanonicalStampsDisabledDocument(t *testing.T) {
	rec := &forkStageRecorder{}
	stage := newForkStage(t, rec, nil)
	disabled := "0"
	stage.taskCtx.Doc.Status = &disabled
	if _, err := stage.ApplyForkCanonical(t.Context(), forkResult(forkChunk), time.Now()); err != nil {
		t.Fatal(err)
	}
	if got := rec.inserted[0][0]["available_int"]; got != 0 {
		t.Fatalf("available_int = %v, want 0 for a disabled document", got)
	}
	rec = &forkStageRecorder{}
	if _, err := newForkStage(t, rec, nil).ApplyForkCanonical(t.Context(), forkResult(forkChunk), time.Now()); err != nil {
		t.Fatal(err)
	}
	if _, stamped := rec.inserted[0][0]["available_int"]; stamped {
		t.Fatal("an enabled document's rows must not be stamped")
	}
}

func TestApplyForkCanonicalCompensatesFailedWrite(t *testing.T) {
	rec := &forkStageRecorder{}
	_, err := newForkStage(t, rec, errors.New("index unavailable")).ApplyForkCanonical(t.Context(), forkResult(forkChunk), time.Now())
	if err == nil {
		t.Fatal("expected write failure")
	}
	if ids, _ := rec.deleted["id"].([]string); len(ids) != 1 || ids[0] != "89ec5e71634ee480" {
		t.Fatalf("compensation = %#v", rec.deleted)
	}
}

func TestApplyForkCanonicalReturnsOutlineWithoutRows(t *testing.T) {
	rec := &forkStageRecorder{}
	result := forkResult()
	result.DocumentMetadata = json.RawMessage(`{"outline":[{"ord":0,"title":"Intro","depth":0,"page":1}]}`)
	res, err := newForkStage(t, rec, nil).ApplyForkCanonical(t.Context(), result, time.Now())
	if err != nil {
		t.Fatal(err)
	}
	if len(rec.inserted) != 0 {
		t.Fatal("no rows must be written")
	}
	outline, ok := res.Metadata["outline"].([]any)
	if !ok || len(outline) != 1 || outline[0].(map[string]any)["page"] != json.Number("1") {
		t.Fatalf("metadata = %#v", res.Metadata)
	}
}

func TestApplyForkCanonicalRejectsForeignScope(t *testing.T) {
	for _, mutate := range []func(*visioncanonical.Result){
		func(r *visioncanonical.Result) { r.Scope.DocID = "doc-2" },
		func(r *visioncanonical.Result) { r.Scope.KBID = "kb-2" },
		func(r *visioncanonical.Result) { r.Scope.TenantID = "tenant-2" },
	} {
		rec := &forkStageRecorder{}
		result := forkResult(forkChunk)
		mutate(result)
		if _, err := newForkStage(t, rec, nil).ApplyForkCanonical(t.Context(), result, time.Now()); err == nil {
			t.Fatal("foreign scope accepted")
		}
		if len(rec.events) != 0 {
			t.Fatalf("side effects before scope check: %v", rec.events)
		}
	}
}
