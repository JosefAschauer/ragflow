//go:build integration

package engine

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"os"
	"regexp"
	"testing"
	"time"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"

	"ragflow/internal/engine/qdrant"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode"
)

// RC-650 X1b P1.6 on the lab's qdrant-go: the compile-store view over the router the engine package builds,
// for a fork-profile dataset (knowledgebase row and profile row, fork mode on). The endpoint and run id come from
// the runner (U7IT_QDRANT_URL, U7IT_RUN); the endpoint must be a private container address (never localhost:6333,
// which is production's Qdrant). Both collections of the dataset are refused when present and dropped in the
// cleanup.

var x1bRunPattern = regexp.MustCompile(`^[a-z0-9]{8,24}$`)

func x1bRaw(t *testing.T, endpoint, method, path string, body any) (int, []byte) {
	t.Helper()
	var data []byte
	if body != nil {
		var err error
		if data, err = json.Marshal(body); err != nil {
			t.Fatal(err)
		}
	}
	req, err := http.NewRequestWithContext(context.Background(), method, endpoint+path, bytes.NewReader(data))
	if err != nil {
		t.Fatal(err)
	}
	req.Header.Set("Content-Type", "application/json")
	resp, err := (&http.Client{Timeout: 30 * time.Second}).Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	out, err := io.ReadAll(resp.Body)
	if err != nil {
		t.Fatal(err)
	}
	return resp.StatusCode, out
}

// x1bPayload reads one point's payload from a collection by raw HTTP; nil when the collection or the point is absent.
func x1bPayload(t *testing.T, endpoint, collection, id string) map[string]any {
	t.Helper()
	sid, err := qdrant.StorageID(id)
	if err != nil {
		t.Fatal(err)
	}
	code, body := x1bRaw(t, endpoint, http.MethodPost, "/collections/"+collection+"/points", map[string]any{"ids": []any{sid}, "with_payload": true})
	if code == http.StatusNotFound {
		return nil
	}
	if code/100 != 2 {
		t.Fatalf("read %s/%s = %d %s", collection, id, code, body)
	}
	var out struct {
		Result []struct {
			Payload map[string]any `json:"payload"`
		} `json:"result"`
	}
	if err := json.Unmarshal(body, &out); err != nil {
		t.Fatal(err)
	}
	if len(out.Result) == 0 {
		return nil
	}
	return out.Result[0].Payload
}

func TestRC650X1BP16_CompileViewCreatesAndInsertsOnTheStore(t *testing.T) {
	endpoint, run := os.Getenv("U7IT_QDRANT_URL"), os.Getenv("U7IT_RUN")
	if endpoint == "" && run == "" {
		t.Skip("U7IT_QDRANT_URL and U7IT_RUN are unset (the lab qdrant-go runner sets them)")
	}
	if !x1bRunPattern.MatchString(run) {
		t.Fatalf("refusing run id %q", run)
	}
	const kb = "x1bp16kb"
	tenant := "u7it" + run
	base := "ragflow_" + tenant
	compile := "chunks_" + base + "_" + kb

	db, err := gorm.Open(sqlite.Open(":memory:"), &gorm.Config{})
	if err != nil {
		t.Fatal(err)
	}
	sqlDB, err := db.DB()
	if err != nil {
		t.Fatal(err)
	}
	sqlDB.SetMaxOpenConns(1)
	if err := db.AutoMigrate(&entity.Knowledgebase{}, &entity.ForkDatasetProfile{}); err != nil {
		t.Fatal(err)
	}
	valid := string(entity.StatusValid)
	for _, row := range []any{
		&entity.Knowledgebase{ID: kb, TenantID: tenant, Name: kb, EmbdID: "embed@x", Permission: string(entity.TenantPermissionMe),
			CreatedBy: tenant, ParserID: string(entity.ParserTypeNaive), ParserConfig: entity.JSONMap{}, Status: &valid},
		&entity.ForkDatasetProfile{KbID: kb, Profile: "fork", ParserConfig: entity.JSONMap{}},
	} {
		if err := db.Create(row).Error; err != nil {
			t.Fatal(err)
		}
	}
	t.Cleanup(forkmode.Set(true))
	router, err := NewQdrantEngineForIntegration(endpoint, func() *gorm.DB { return db })
	if err != nil {
		t.Fatal(err)
	}
	view := CompileStore(router)
	if _, ok := view.(*compileStoreView); !ok {
		t.Fatalf("CompileStore(router) = %T, want the view", view)
	}
	for _, name := range []string{compile, base} {
		if code, _ := x1bRaw(t, endpoint, http.MethodGet, "/collections/"+name, nil); code != http.StatusNotFound {
			t.Fatalf("collection %s answers %d before the test, want 404; nothing created", name, code)
		}
		t.Cleanup(func() {
			if code, body := x1bRaw(t, endpoint, http.MethodDelete, "/collections/"+name, nil); code/100 != 2 && code != http.StatusNotFound {
				t.Errorf("drop %s = %d %s", name, code, body)
			}
		})
	}
	ctx := context.Background()
	row := func() []map[string]interface{} {
		return []map[string]interface{}{{"id": "x1b-p16-row", "doc_id": kb, "compile_kwd": "wiki", "content_with_weight": "compiled"}}
	}

	t.Run("a vector-less insert before the store exists is refused as missing", func(t *testing.T) {
		_, err := view.InsertChunks(ctx, row(), base, kb, "")
		if !errors.Is(err, qdrant.ErrStoreMissing) {
			t.Fatalf("InsertChunks = %v, want ErrStoreMissing", err)
		}
		if code, _ := x1bRaw(t, endpoint, http.MethodGet, "/collections/"+compile, nil); code != http.StatusNotFound {
			t.Fatalf("compile collection answers %d after the refused insert, want 404", code)
		}
		if code, _ := x1bRaw(t, endpoint, http.MethodGet, "/collections/"+base, nil); code != http.StatusNotFound {
			t.Fatalf("tenant collection answers %d after the refused insert, want 404", code)
		}
	})

	t.Run("create at size 2 through the view, then the same insert lands on the store", func(t *testing.T) {
		if err := view.CreateChunkStore(ctx, base, kb, 2, "", ""); err != nil {
			t.Fatalf("CreateChunkStore = %v, want nil", err)
		}
		code, body := x1bRaw(t, endpoint, http.MethodGet, "/collections/"+compile, nil)
		if code != http.StatusOK {
			t.Fatalf("compile collection answers %d after the create, want 200", code)
		}
		var info struct {
			Result struct {
				Config struct {
					Params struct {
						Vectors map[string]struct {
							Size int `json:"size"`
						} `json:"vectors"`
					} `json:"params"`
				} `json:"config"`
			} `json:"result"`
		}
		if err := json.Unmarshal(body, &info); err != nil {
			t.Fatal(err)
		}
		if got := info.Result.Config.Params.Vectors["q_2_vec"].Size; got != 2 {
			t.Fatalf("compile collection vectors = %v, want q_2_vec of size 2", info.Result.Config.Params.Vectors)
		}
		if _, err := view.InsertChunks(ctx, row(), base, kb, ""); err != nil {
			t.Fatalf("InsertChunks after the create = %v, want nil", err)
		}
		stored := x1bPayload(t, endpoint, compile, "x1b-p16-row")
		if stored == nil || stored["content_with_weight"] != "compiled" || stored["kb_id"] != kb {
			t.Fatalf("stored row = %v, want the compiled row in the compile collection", stored)
		}
		if code, _ := x1bRaw(t, endpoint, http.MethodGet, "/collections/"+base, nil); code != http.StatusNotFound {
			t.Fatalf("tenant collection answers %d, want 404 (untouched)", code)
		}
	})
}
