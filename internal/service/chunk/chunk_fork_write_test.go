package chunk

import (
	"context"
	"encoding/base64"
	"strings"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode/forkmodetest"
	"ragflow/internal/permission"
	"ragflow/internal/service"
)

// forkChunkWriteFixture seeds kb-1 (tenant-1, with doc-a and chunk-1) and, when
// fork is set, its fork profile row. It installs the image storage and counts
// the derive calls of the service it returns.
func forkChunkWriteFixture(t *testing.T, fork bool) (*ChunkService, *faultStorage, *updateChunkTestEngine, *int, context.Context) {
	t.Helper()
	forkmodetest.On(t)
	db := setupChunkTestDB(t)
	pushChunkTestDB(t, db)
	insertChunkTestUserTenant(t, "user-1", "tenant-1")
	insertChunkTestKB(t, "kb-1", "tenant-1")
	insertChunkTestDoc(t, "doc-a", "kb-1")
	if fork {
		if err := db.Create(&entity.ForkDatasetProfile{KbID: "kb-1", Profile: entity.ForkProfileV1}).Error; err != nil {
			t.Fatalf("seed fork profile: %v", err)
		}
	}
	ctx := chunkTestContext(t, "user-1", "tenant-1")
	fs := installImageStorage(t)
	engine := &updateChunkTestEngine{existingChunk: map[string]interface{}{
		"doc_id":              "doc-a",
		"content_with_weight": "existing content",
	}}
	derives := 0
	derived := addChunkLegacyDerivedFunc(nil, nil)
	svc := &ChunkService{
		docEngine:              engine,
		kbDAO:                  dao.NewKnowledgebaseDAO(),
		documentDAO:            dao.NewDocumentDAO(),
		checkDatasetAccessFunc: func(string) error { return nil },
		numTokensFunc:          func(text string) int { return len(text) },
		postProcessDerivedFunc: func(ctx context.Context, doc *entity.Document, kb *entity.Knowledgebase, language string, d, existing map[string]interface{}) error {
			derives++
			return derived(ctx, doc, kb, language, d, existing)
		},
		incrementChunkStatsFunc: func(string, string, int64, int64, float64) error { return nil },
	}
	return svc, fs, engine, &derives, ctx
}

func forkWriteImage(t *testing.T) *string {
	return strPtr(base64.StdEncoding.EncodeToString(restoreImage(t)))
}

type codedError interface {
	error
	Code() common.ErrorCode
}

// DC: a chunk add or edit on a fork-profile dataset is refused by name in both
// prechecks and again in AddChunk/UpdateChunk, before the image store and the
// derive stage; an upstream-profile dataset is written.
func TestChunkWritesRefuseForkProfileDatasets(t *testing.T) {
	replace := imageUpdateModeReplace
	addReq := func(t *testing.T) *service.AddChunkRequest {
		return &service.AddChunkRequest{DatasetID: "kb-1", DocumentID: "doc-a", Content: "new chunk", ImageBase64: forkWriteImage(t)}
	}
	updateReq := func(t *testing.T) *service.UpdateChunkRequest {
		return &service.UpdateChunkRequest{DatasetID: "kb-1", DocumentID: "doc-a", ChunkID: "chunk-1",
			ImageBase64: forkWriteImage(t), ImageUpdateMode: &replace}
	}
	sites := []struct {
		name string
		call func(t *testing.T, svc *ChunkService, ctx context.Context) error
		// served reports, for the upstream-profile cell, that the write landed.
		served func(engine *updateChunkTestEngine) bool
	}{
		{"PrecheckAddChunk", func(t *testing.T, svc *ChunkService, ctx context.Context) error {
			return svc.PrecheckAddChunk(ctx, addReq(t))
		}, nil},
		{"AddChunk", func(t *testing.T, svc *ChunkService, ctx context.Context) error {
			_, err := svc.AddChunk(ctx, addReq(t))
			return err
		}, nil},
		{"PrecheckUpdateChunk", func(t *testing.T, svc *ChunkService, ctx context.Context) error {
			return svc.PrecheckUpdateChunk(ctx, updateReq(t))
		}, nil},
		{"UpdateChunk", func(t *testing.T, svc *ChunkService, ctx context.Context) error {
			return svc.UpdateChunk(ctx, updateReq(t))
		}, func(engine *updateChunkTestEngine) bool { return len(engine.updateCalls) == 1 }},
	}
	for _, site := range sites {
		t.Run(site.name+" fork", func(t *testing.T) {
			svc, fs, engine, derives, ctx := forkChunkWriteFixture(t, true)
			err := site.call(t, svc, ctx)
			coded, ok := err.(codedError)
			if !ok || coded.Code() != common.CodeDataError || !strings.Contains(err.Error(), "fork_chunk_write") {
				t.Fatalf("%s on a fork dataset = %v, want the fork_chunk_write data error", site.name, err)
			}
			if fs.puts != 0 || fs.removes != 0 || *derives != 0 || len(engine.updateCalls) != 0 {
				t.Fatalf("puts %d, removes %d, derives %d, updates %d; want nothing stored, derived or written",
					fs.puts, fs.removes, *derives, len(engine.updateCalls))
			}
		})
		if site.served == nil {
			continue
		}
		t.Run(site.name+" upstream", func(t *testing.T) {
			svc, fs, engine, derives, ctx := forkChunkWriteFixture(t, false)
			if err := site.call(t, svc, ctx); err != nil {
				t.Fatalf("%s on an upstream-profile dataset = %v, want it served", site.name, err)
			}
			if !site.served(engine) || fs.puts != 1 || *derives != 1 {
				t.Fatalf("puts %d, derives %d, updates %d; want the write served", fs.puts, *derives, len(engine.updateCalls))
			}
		})
	}
	t.Run("AddChunk upstream", func(t *testing.T) {
		forkmodetest.On(t)
		db := setupChunkTestDB(t)
		pushChunkTestDB(t, db)
		insertChunkTestKB(t, "kb-1", "user-1")
		insertChunkTestDoc(t, "doc-1", "kb-1")
		chunkTestContext(t, "user-1", "user-1")
		fs := installImageStorage(t)
		engine := &addChunkTestEngine{}
		svc := &ChunkService{
			docEngine:               engine,
			kbDAO:                   dao.NewKnowledgebaseDAO(),
			documentDAO:             dao.NewDocumentDAO(),
			checkDatasetAccessFunc:  func(string) error { return nil },
			numTokensFunc:           func(text string) int { return len(text) },
			postProcessDerivedFunc:  addChunkLegacyDerivedFunc(nil, nil),
			incrementChunkStatsFunc: func(string, string, int64, int64, float64) error { return nil },
		}
		_, err := svc.AddChunk(permission.WithIdentity(t.Context(), "user-1", "user-1"), &service.AddChunkRequest{
			DatasetID: "kb-1", DocumentID: "doc-1", Content: "new chunk", ImageBase64: forkWriteImage(t)})
		if err != nil || len(engine.insertedChunks) != 1 || fs.puts != 1 {
			t.Fatalf("AddChunk on an upstream-profile dataset = %v (inserted %d, puts %d), want it served", err, len(engine.insertedChunks), fs.puts)
		}
	})
	t.Run("profile read fails", func(t *testing.T) {
		svc, fs, _, _, ctx := forkChunkWriteFixture(t, false)
		if err := dao.DB.Migrator().DropTable(&entity.ForkDatasetProfile{}); err != nil {
			t.Fatal(err)
		}
		err := svc.UpdateChunk(ctx, updateReq(t))
		coded, ok := err.(codedError)
		if !ok || coded.Code() != common.CodeServerError || fs.puts != 0 {
			t.Fatalf("UpdateChunk with an unreadable profile = %v (puts %d), want a server error before the store", err, fs.puts)
		}
	})
}
