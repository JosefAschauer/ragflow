package chunk

import (
	"encoding/base64"
	"errors"
	"reflect"
	"strings"
	"testing"

	"ragflow/internal/dao"
	"ragflow/internal/service"
)

// A request that changes content and removes or replaces the chunk's image
// schedules the Wiki refresh even when the old object cannot be deleted: the
// index update has already committed by then, so the edit is live and a
// compiled product may quote the rewritten text. The request still answers
// with the removal error.
func TestUpdateChunkMarksWikiDirtyWhenImageRemovalFails(t *testing.T) {
	imageBase64 := base64.StdEncoding.EncodeToString([]byte("image-bytes"))
	for _, tc := range []struct {
		name        string
		mode        string
		imageBase64 *string
		removeErr   error
	}{
		{"remove mode, removal fails", imageUpdateModeRemove, nil, errors.New("storage unavailable")},
		{"replace mode, removal fails", imageUpdateModeReplace, &imageBase64, errors.New("storage unavailable")},
		{"remove mode, removal succeeds", imageUpdateModeRemove, nil, nil},
	} {
		t.Run(tc.name, func(t *testing.T) {
			db := setupChunkTestDB(t)
			pushChunkTestDB(t, db)
			insertChunkTestUserTenant(t, "user-1", "tenant-1")
			insertChunkTestKB(t, "kb-1", "tenant-1")
			insertChunkTestDoc(t, "doc-a", "kb-1")

			engine := &updateChunkTestEngine{
				existingChunk: map[string]interface{}{
					"doc_id":              "doc-a",
					"content_with_weight": "existing content",
					"img_id":              "kb-1-chunk-1-old",
				},
			}
			var removed []string
			var wikiChunkIDs [][]string
			svc := &ChunkService{
				postProcessDerivedFunc:  noOpDerivedFunc(),
				docEngine:               engine,
				kbDAO:                   dao.NewKnowledgebaseDAO(),
				tokenizeFunc:            func(text, _ string) (string, error) { return text, nil },
				fineGrainedTokenizeFunc: func(text, _ string) (string, error) { return text, nil },
				storeChunkImageFunc: func(string, string, string, []byte, string) (string, error) {
					return "chunk-1-new", nil
				},
				removeChunkImageFunc: func(bucket, objectKey string) error {
					removed = append(removed, bucket+"/"+objectKey)
					return tc.removeErr
				},
				markWikiDirtyFunc: func(_, _, _ string, chunkIDs []string, _ int64) {
					wikiChunkIDs = append(wikiChunkIDs, chunkIDs)
				},
			}

			mode := tc.mode
			content := "updated content"
			err := svc.UpdateChunk(chunkTestContext(t, "user-1", "tenant-1"), &service.UpdateChunkRequest{
				DatasetID:       "kb-1",
				DocumentID:      "doc-a",
				ChunkID:         "chunk-1",
				Content:         &content,
				ImageUpdateMode: &mode,
				ImageBase64:     tc.imageBase64,
			})
			if tc.removeErr != nil {
				if err == nil || !strings.Contains(err.Error(), "Failed to remove chunk image") {
					t.Fatalf("UpdateChunk() error = %v, want the removal failure", err)
				}
			} else if err != nil {
				t.Fatalf("UpdateChunk() error = %v", err)
			}
			if want := []string{"kb-1/chunk-1-old"}; !reflect.DeepEqual(removed, want) {
				t.Fatalf("removed = %v, want %v (the old object's removal must be attempted once)", removed, want)
			}
			if len(engine.updateCalls) != 1 {
				t.Fatalf("UpdateChunks calls = %d, want 1", len(engine.updateCalls))
			}
			if want := [][]string{{"chunk-1"}}; !reflect.DeepEqual(wikiChunkIDs, want) {
				t.Fatalf("markWikiDirty calls = %v, want %v (the index update already committed)", wikiChunkIDs, want)
			}
		})
	}
}
