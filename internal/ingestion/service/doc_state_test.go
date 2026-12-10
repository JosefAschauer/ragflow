//
//  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
//
//  Licensed under the Apache License, Version 2.0 (the "License");
//  you may not use this file except in compliance with the License.
//  You may obtain a copy of the License at
//
//      http://www.apache.org/licenses/LICENSE-2.0
//
//  Unless required by applicable law or agreed to in writing, software
//  distributed under the License is distributed on an "AS IS" BASIS,
//  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
//  See the License for the specific language governing permissions and
//  limitations under the License.
//

package service

import (
	"context"
	"reflect"
	"testing"
	"time"

	"ragflow/internal/entity"
	"ragflow/internal/forkmode/forkmodetest"
	taskpkg "ragflow/internal/ingestion/task"
	"ragflow/internal/ingestion/testutil"
)

type stubDocStateSvc struct {
	metaData        map[string]any
	gotDocID        string
	gotKbID         string
	gotChunkNum     int
	gotTokenNum     int
	gotDuration     float64
	setCalled       bool
	incrementCalled bool
	lockedDocs      []string
	inLock          bool
	unlocked        []string // metadata reads/writes made outside the lock
}

func (s *stubDocStateSvc) GetDocumentMetadataByID(ctx context.Context, docID string) (map[string]any, error) {
	if !s.inLock {
		s.unlocked = append(s.unlocked, "get")
	}
	if s.metaData == nil {
		return make(map[string]any), nil
	}
	return s.metaData, nil
}

func (s *stubDocStateSvc) SetDocumentMetadata(ctx context.Context, docID string, meta map[string]any) error {
	if !s.inLock {
		s.unlocked = append(s.unlocked, "set")
	}
	s.setCalled = true
	// A full overwrite, as the real SetDocumentMetadata is.
	s.metaData = make(map[string]any, len(meta))
	for k, v := range meta {
		s.metaData[k] = v
	}
	return nil
}

func (s *stubDocStateSvc) WithDocumentMetadataLock(ctx context.Context, docID string, fn func(context.Context) error) error {
	s.lockedDocs = append(s.lockedDocs, docID)
	s.inLock = true
	defer func() { s.inLock = false }()
	return fn(ctx)
}

// recordingChunkDeleter records what the finalizer asks the engine to delete.
type recordingChunkDeleter struct {
	conditions []map[string]interface{}
	indexNames []string
}

func (d *recordingChunkDeleter) DeleteChunks(_ context.Context, condition map[string]interface{}, baseName, _ string) (int64, error) {
	d.conditions = append(d.conditions, condition)
	d.indexNames = append(d.indexNames, baseName)
	ids, _ := condition["id"].([]string)
	return int64(len(ids)), nil
}

// TestRemoveDroppedChunksDeletesTheRowsAReparseLeftOut pins the second half of a
// re-parse: the chunks the new run did not produce leave the index, so the chunk
// list and retrieval stop showing them. Their history rows stay, so a document
// version recorded before the parse can still bring them back.
func TestRemoveDroppedChunksDeletesTheRowsAReparseLeftOut(t *testing.T) {
	forkmodetest.Off(t)
	deleter := &recordingChunkDeleter{}
	u := &docStateUpdater{engine: deleter}
	result := &taskpkg.PipelineResult{DocID: "doc-1", KbID: "kb-1", TenantID: "tenant-1"}

	u.removeDroppedChunks(t.Context(), result, []string{"chunk-1", "chunk-2"})

	if len(deleter.conditions) != 1 {
		t.Fatalf("delete calls = %d, want 1", len(deleter.conditions))
	}
	if got := deleter.indexNames[0]; got != "ragflow_tenant-1" {
		t.Fatalf("index = %q, want ragflow_tenant-1", got)
	}
	if got, _ := deleter.conditions[0]["id"].([]string); !reflect.DeepEqual(got, []string{"chunk-1", "chunk-2"}) {
		t.Fatalf("deleted ids = %v", got)
	}

	// Nothing dropped, no tenant and no engine all leave the index alone.
	u.removeDroppedChunks(t.Context(), result, nil)
	u.removeDroppedChunks(t.Context(), &taskpkg.PipelineResult{DocID: "doc-1", KbID: "kb-1"}, []string{"chunk-3"})
	(&docStateUpdater{}).removeDroppedChunks(t.Context(), result, []string{"chunk-4"})
	if len(deleter.conditions) != 1 {
		t.Fatalf("delete calls = %d, want the no-op cases to add none", len(deleter.conditions))
	}
}

// TestRemoveDroppedChunksKeepsForkProfileRows pins the fork refusal: a
// fork-profile dataset's rows leave the index only through its purge under the
// document's run lease (rebase invariants L23, L24), so the ids a fork result
// dropped delete nothing, even with a tenant on the result.
func TestRemoveDroppedChunksKeepsForkProfileRows(t *testing.T) {
	forkmodetest.On(t)
	db := testutil.SetupTestDB(t)
	t.Cleanup(testutil.ReplaceDBForTest(t, db))
	if err := db.Create(&entity.ForkDatasetProfile{KbID: "kb-1", Profile: entity.ForkProfileV1}).Error; err != nil {
		t.Fatal(err)
	}
	deleter := &recordingChunkDeleter{}
	u := &docStateUpdater{engine: deleter}
	u.removeDroppedChunks(t.Context(), &taskpkg.PipelineResult{DocID: "doc-1", KbID: "kb-1", TenantID: "tenant-1"}, []string{"chunk-1"})
	if len(deleter.conditions) != 0 {
		t.Fatalf("delete calls = %v, want none for a fork-profile dataset", deleter.conditions)
	}
}

// TestRemoveDroppedChunksDeletesForADatasetWithoutAProfile pins the other side
// of the fork refusal: in fork mode a dataset without a fork profile is
// upstream's, and the ids its re-parse dropped leave the index.
func TestRemoveDroppedChunksDeletesForADatasetWithoutAProfile(t *testing.T) {
	forkmodetest.On(t)
	db := testutil.SetupTestDB(t)
	t.Cleanup(testutil.ReplaceDBForTest(t, db))
	deleter := &recordingChunkDeleter{}
	u := &docStateUpdater{engine: deleter}
	u.removeDroppedChunks(t.Context(), &taskpkg.PipelineResult{DocID: "doc-1", KbID: "kb-1", TenantID: "tenant-1"}, []string{"chunk-1"})
	if len(deleter.conditions) != 1 {
		t.Fatalf("delete calls = %d, want 1 for a dataset without a fork profile in fork mode", len(deleter.conditions))
	}
	if got, _ := deleter.conditions[0]["id"].([]string); !reflect.DeepEqual(got, []string{"chunk-1"}) {
		t.Fatalf("deleted ids = %v, want [chunk-1]", got)
	}
}

// TestRemoveDroppedChunksKeepsRowsWhenTheProfileIsUnreadable pins the refusal's
// failure side: a profile read that fails (here the fork profile table is
// missing) deletes nothing and says so in a warning.
func TestRemoveDroppedChunksKeepsRowsWhenTheProfileIsUnreadable(t *testing.T) {
	forkmodetest.On(t)
	db := testutil.SetupTestDB(t)
	t.Cleanup(testutil.ReplaceDBForTest(t, db))
	if err := db.Migrator().DropTable(&entity.ForkDatasetProfile{}); err != nil {
		t.Fatal(err)
	}
	logs := captureWarns(t)
	deleter := &recordingChunkDeleter{}
	u := &docStateUpdater{engine: deleter}
	u.removeDroppedChunks(t.Context(), &taskpkg.PipelineResult{DocID: "doc-1", KbID: "kb-1", TenantID: "tenant-1"}, []string{"chunk-1"})
	if len(deleter.conditions) != 0 {
		t.Fatalf("delete calls = %v, want none when the fork profile cannot be read", deleter.conditions)
	}
	if warned := logs.FilterMessageSnippet("fork profile is unreadable").Len(); warned != 1 {
		t.Fatalf("unreadable-profile warnings = %d, want 1", warned)
	}
}

func (s *stubDocStateSvc) ApplyDocCounts(ctx context.Context, docID, kbID string, chunkNum, tokenNum int, duration float64) error {
	s.incrementCalled = true
	s.gotDocID = docID
	s.gotKbID = kbID
	s.gotChunkNum = chunkNum
	s.gotTokenNum = tokenNum
	s.gotDuration = duration
	return nil
}

func TestDocStateUpdater_NilResultIsNoop(t *testing.T) {
	svc := &stubDocStateSvc{}
	u := &docStateUpdater{docSvc: svc}
	ctx := t.Context()
	u.apply(ctx, nil)
	if svc.setCalled || svc.incrementCalled {
		t.Fatal("nil result must not touch document state")
	}
}

func TestDocStateUpdater_EmptyMetadataSkipsMerge(t *testing.T) {
	svc := &stubDocStateSvc{}
	u := &docStateUpdater{docSvc: svc}
	ctx := t.Context()
	u.apply(ctx, &taskpkg.PipelineResult{DocID: "doc-1", KbID: "kb-1", ChunkCount: 3, TokenConsumption: 100})
	if svc.setCalled {
		t.Fatal("empty metadata must not call SetDocumentMetadata")
	}
	if !svc.incrementCalled {
		t.Fatal("counter must still be bumped")
	}
	if svc.gotChunkNum != 3 || svc.gotTokenNum != 100 {
		t.Fatalf("chunk=%d token=%d, want 3/100", svc.gotChunkNum, svc.gotTokenNum)
	}
}

func TestDocStateUpdater_MergesNewKeys(t *testing.T) {
	svc := &stubDocStateSvc{metaData: map[string]any{"existing": "old"}}
	u := &docStateUpdater{docSvc: svc}
	ctx := t.Context()
	u.apply(ctx, &taskpkg.PipelineResult{DocID: "doc-1", Metadata: map[string]any{"new_key": "value"}, ChunkCount: 1, TokenConsumption: 10})
	if svc.metaData["existing"] != "old" {
		t.Errorf("existing key should be preserved: got %q", svc.metaData["existing"])
	}
	if svc.metaData["new_key"] != "value" {
		t.Errorf("new_key = %q, want \"value\"", svc.metaData["new_key"])
	}
}

func TestDocStateUpdater_MetadataMergesHoldTheDocumentLock(t *testing.T) {
	svc := &stubDocStateSvc{metaData: map[string]any{"existing": "old"}}
	u := &docStateUpdater{docSvc: svc}
	u.apply(t.Context(), &taskpkg.PipelineResult{DocID: "doc-1", Metadata: map[string]any{"k": "v"},
		AutoMetadataEnabled: true, BuiltInMetadataConfig: []any{map[string]any{"key": "file_name"}}, DocName: "a.pdf"})
	if len(svc.unlocked) != 0 {
		t.Fatalf("metadata accessed outside the lock: %v", svc.unlocked)
	}
	if len(svc.lockedDocs) != 2 || svc.lockedDocs[0] != "doc-1" || svc.lockedDocs[1] != "doc-1" {
		t.Fatalf("locked = %v, want both merges on doc-1", svc.lockedDocs)
	}
}

func TestDocStateUpdater_PreservesExistingKey(t *testing.T) {
	svc := &stubDocStateSvc{metaData: map[string]any{"author": "Alice"}}
	u := &docStateUpdater{docSvc: svc}
	ctx := t.Context()
	u.apply(ctx, &taskpkg.PipelineResult{DocID: "doc-1", Metadata: map[string]any{"author": "Bob"}, ChunkCount: 1, TokenConsumption: 10})
	if svc.metaData["author"] != "Alice" {
		t.Errorf("existing key must NOT be overwritten: got %q", svc.metaData["author"])
	}
}

func TestDocStateUpdater_UnionsListValues(t *testing.T) {
	// Stored doc metadata already has a list value; a new run extracts more
	// (possibly overlapping) values. The merge must union + de-dupe, matching
	// Python update_metadata_to(metadata, existing_meta).
	svc := &stubDocStateSvc{metaData: map[string]any{"people": []string{"关羽", "张辽"}}}
	u := &docStateUpdater{docSvc: svc}
	ctx := t.Context()
	u.apply(ctx, &taskpkg.PipelineResult{
		DocID:      "doc-1",
		Metadata:   map[string]any{"people": []string{"张辽", "刘备"}},
		ChunkCount: 1, TokenConsumption: 10,
	})
	got, ok := svc.metaData["people"].([]string)
	if !ok {
		t.Fatalf("people should be []string, got %T", svc.metaData["people"])
	}
	want := []string{"张辽", "刘备", "关羽"}
	if len(got) != len(want) {
		t.Fatalf("people=%v, want union %v", got, want)
	}
	seen := map[string]bool{}
	for _, p := range got {
		if seen[p] {
			t.Fatalf("duplicate %q in %v", p, got)
		}
		seen[p] = true
	}
	for _, w := range want {
		if !seen[w] {
			t.Fatalf("missing %q in %v", w, got)
		}
	}
}

func TestDocStateUpdater_PreservesExistingScalar(t *testing.T) {
	// Python update_metadata_to keeps the stored scalar when both sides carry
	// a scalar for the same key (stored wins).
	svc := &stubDocStateSvc{metaData: map[string]any{"author": "Alice"}}
	u := &docStateUpdater{docSvc: svc}
	ctx := t.Context()
	u.apply(ctx, &taskpkg.PipelineResult{
		DocID:      "doc-1",
		Metadata:   map[string]any{"author": "Bob"},
		ChunkCount: 1, TokenConsumption: 10,
	})
	if svc.metaData["author"] != "Alice" {
		t.Fatalf("stored scalar must win: got %q", svc.metaData["author"])
	}
}

func TestDocStateUpdater_IncrementArgs(t *testing.T) {
	svc := &stubDocStateSvc{}
	u := &docStateUpdater{docSvc: svc}
	ctx := t.Context()
	u.apply(ctx, &taskpkg.PipelineResult{DocID: "doc-1", KbID: "kb-1", ChunkCount: 10, TokenConsumption: 100})
	if svc.gotDocID != "doc-1" || svc.gotKbID != "kb-1" {
		t.Fatalf("docID=%q kbID=%q, want doc-1/kb-1", svc.gotDocID, svc.gotKbID)
	}
	if svc.gotChunkNum != 10 || svc.gotTokenNum != 100 {
		t.Fatalf("chunk=%d token=%d, want 10/100", svc.gotChunkNum, svc.gotTokenNum)
	}
	if svc.gotDuration != 0 {
		t.Fatalf("duration=%f, want 0", svc.gotDuration)
	}
}

func TestDocStateUpdater_AppliesBuiltInMetadata(t *testing.T) {
	svc := &stubDocStateSvc{metaData: map[string]any{"category": "finance"}}
	u := &docStateUpdater{docSvc: svc}
	ctx := t.Context()
	u.apply(ctx, &taskpkg.PipelineResult{
		DocID:               "doc-1",
		DocName:             "annual-report.pdf",
		AutoMetadataEnabled: true,
		BuiltInMetadataConfig: []any{
			map[string]any{"key": "update_time", "type": "time"},
			map[string]any{"key": "file_name", "type": "string"},
		},
		ChunkCount: 1, TokenConsumption: 10,
	})
	if svc.metaData["file_name"] != "annual-report.pdf" {
		t.Errorf("file_name = %v, want annual-report.pdf", svc.metaData["file_name"])
	}
	updateTime, ok := svc.metaData["update_time"].(string)
	if !ok {
		t.Fatalf("update_time = %T, want string", svc.metaData["update_time"])
	}
	if _, err := time.Parse("2006-01-02 15:04:05", updateTime); err != nil {
		t.Errorf("update_time = %q, want 2006-01-02 15:04:05 format", updateTime)
	}
	if svc.metaData["category"] != "finance" {
		t.Errorf("existing metadata must be preserved: category = %v", svc.metaData["category"])
	}
}

func TestDocStateUpdater_BuiltInMetadataGatedOff(t *testing.T) {
	svc := &stubDocStateSvc{metaData: map[string]any{}}
	u := &docStateUpdater{docSvc: svc}
	ctx := t.Context()
	u.apply(ctx, &taskpkg.PipelineResult{
		DocID:                 "doc-1",
		DocName:               "annual-report.pdf",
		AutoMetadataEnabled:   false,
		BuiltInMetadataConfig: []any{map[string]any{"key": "file_name", "type": "string"}},
		ChunkCount:            1, TokenConsumption: 10,
	})
	if _, ok := svc.metaData["file_name"]; ok {
		t.Errorf("built-in metadata must not be applied when auto-metadata is disabled: %v", svc.metaData)
	}
}

func TestDocStateUpdater_BuiltInMetadataOverwritesExisting(t *testing.T) {
	svc := &stubDocStateSvc{metaData: map[string]any{"update_time": "2020-01-01 00:00:00"}}
	u := &docStateUpdater{docSvc: svc}
	ctx := t.Context()
	u.apply(ctx, &taskpkg.PipelineResult{
		DocID:                 "doc-1",
		DocName:               "annual-report.pdf",
		AutoMetadataEnabled:   true,
		BuiltInMetadataConfig: []any{map[string]any{"key": "update_time", "type": "time"}},
		ChunkCount:            1, TokenConsumption: 10,
	})
	if svc.metaData["update_time"] == "2020-01-01 00:00:00" {
		t.Errorf("built-in update_time must overwrite the stored value: %v", svc.metaData["update_time"])
	}
	if _, ok := svc.metaData["update_time"].(string); !ok {
		t.Fatalf("update_time = %T, want string", svc.metaData["update_time"])
	}
}

func TestDocStateUpdater_BuiltInMetadataEmptyConfig(t *testing.T) {
	svc := &stubDocStateSvc{metaData: map[string]any{}}
	u := &docStateUpdater{docSvc: svc}
	ctx := t.Context()
	u.apply(ctx, &taskpkg.PipelineResult{
		DocID: "doc-1", DocName: "annual-report.pdf",
		AutoMetadataEnabled: true,
		ChunkCount:          1, TokenConsumption: 10,
	})
	if len(svc.metaData) != 0 {
		t.Errorf("empty built-in config must be a no-op, got %v", svc.metaData)
	}
}

func TestDocStateUpdater_BuiltInNotWrittenWhenEnabledFalse(t *testing.T) {
	svc := &stubDocStateSvc{metaData: map[string]any{}}
	u := &docStateUpdater{docSvc: svc}
	ctx := t.Context()
	u.apply(ctx, &taskpkg.PipelineResult{
		DocID:               "doc-1",
		DocName:             "report.pdf",
		AutoMetadataEnabled: false,
		BuiltInMetadataConfig: []any{
			map[string]any{"key": "file_name", "type": "string"},
			map[string]any{"key": "update_time", "type": "time"},
		},
		Metadata:         map[string]any{"author": "Alice"},
		ChunkCount:       1,
		TokenConsumption: 1,
	})
	if _, ok := svc.metaData["file_name"]; ok {
		t.Fatalf("built_in must not be written when enabled=false, got %v", svc.metaData)
	}
	if _, ok := svc.metaData["update_time"]; ok {
		t.Fatalf("built_in must not be written when enabled=false, got %v", svc.metaData)
	}
	if svc.metaData["author"] != "Alice" {
		t.Fatalf("custom metadata should still be written even when built_in is off, got %v", svc.metaData)
	}
}

func TestDocStateUpdater_ManagedMetadataClearsStaleKeysAndPreservesUserFields(t *testing.T) {
	t.Run("re-parse removes stale managed keys and keeps user fields", func(t *testing.T) {
		svc := &stubDocStateSvc{metaData: map[string]any{
			"highest_degree":        "硕士",
			"work_experience_years": 6.0,
			"skills":                []string{"Go", "OldSkill"},
			"interview_stage":       "二面",
		}}
		u := &docStateUpdater{docSvc: svc}
		u.apply(t.Context(), &taskpkg.PipelineResult{
			DocID: "doc-1",
			Metadata: map[string]any{
				"highest_degree": "硕士",
				"skills":         []string{"Go", "Rust"},
			},
			ManagedMetadataKeys: []string{"highest_degree", "work_experience_years", "skills", "certificates"},
		})
		if !svc.setCalled {
			t.Fatal("expected SetDocumentMetadata to be called")
		}
		if _, exists := svc.metaData["work_experience_years"]; exists {
			t.Fatalf("stale work_experience_years must be deleted on re-parse, got %#v", svc.metaData)
		}
		if svc.metaData["interview_stage"] != "二面" {
			t.Fatalf("user-maintained interview_stage must be preserved, got %#v", svc.metaData)
		}
		if !reflect.DeepEqual(svc.metaData["skills"], []string{"Go", "Rust"}) {
			t.Fatalf("skills = %#v, want [Go Rust]", svc.metaData["skills"])
		}
	})

	t.Run("all-empty re-parse still cleans stale managed keys", func(t *testing.T) {
		svc := &stubDocStateSvc{metaData: map[string]any{
			"work_experience_years": 5.0,
			"interview_stage":       "终面",
		}}
		u := &docStateUpdater{docSvc: svc}
		u.apply(t.Context(), &taskpkg.PipelineResult{
			DocID:               "doc-1",
			Metadata:            nil,
			ManagedMetadataKeys: []string{"work_experience_years", "highest_degree"},
		})
		if !svc.setCalled {
			t.Fatal("expected SetDocumentMetadata to be called when stale managed keys exist")
		}
		if _, exists := svc.metaData["work_experience_years"]; exists {
			t.Fatalf("stale managed key must be cleared even when Metadata is empty: %#v", svc.metaData)
		}
		if svc.metaData["interview_stage"] != "终面" {
			t.Fatalf("user-maintained key lost: %#v", svc.metaData)
		}
	})
}
