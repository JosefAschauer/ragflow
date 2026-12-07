package forkrun

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"net/http/httptest"
	"reflect"
	"strings"
	"sync"
	"testing"

	"ragflow/internal/dao"
	"ragflow/internal/engine/qdrant"
	"ragflow/internal/entity"

	"gorm.io/gorm"
)

// The vision lifecycle at an explicit generation (P-RC267 U6, design L2-L4).

// seedVisionKB gives db the knowledgebase row kb1 of tenant t1 at the vision
// generation.
func seedVisionKB(t *testing.T, db *gorm.DB, generation int32) {
	t.Helper()
	if err := db.AutoMigrate(&entity.Knowledgebase{}); err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.Knowledgebase{ID: "kb1", TenantID: "t1", Name: "kb", EmbdID: "e",
		VisionGeneration: generation}).Error; err != nil {
		t.Fatal(err)
	}
}

// onKnowledgebaseRead registers fn after every query of the knowledgebase
// table and returns the number of such queries so far.
func onKnowledgebaseRead(t *testing.T, db *gorm.DB, fn func(tx *gorm.DB, n int)) func() int {
	t.Helper()
	n := 0
	name := "test:knowledgebase-read:" + t.Name()
	if err := db.Callback().Query().After("gorm:query").Register(name, func(tx *gorm.DB) {
		if tx.Statement.Table != "knowledgebase" {
			return
		}
		n++
		if fn != nil {
			fn(tx, n)
		}
	}); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = db.Callback().Query().Remove(name) })
	return func() int { return n }
}

// E7: the purge reads the dataset's generation once, before the image-id
// read, and passes it to both vision calls. A bump after the first read
// would show a second read. The ledger is stamped at 17 too, so the purge
// names no other generation (U9 C1 adds the ledger's; purge_generations_test.go).
func TestPurgeDocumentReadsTheGenerationOnce(t *testing.T) {
	db := purgeDB(t)
	seedVisionKB(t, db, 17)
	if err := db.Model(&entity.Task{}).Where("id = ?", "range-1").Update("vision_generation", 17).Error; err != nil {
		t.Fatal(err)
	}
	var statement string
	reads := onKnowledgebaseRead(t, db, func(tx *gorm.DB, n int) {
		if n == 1 {
			statement = tx.Statement.SQL.String()
			if err := tx.Session(&gorm.Session{NewDB: true}).Exec("UPDATE knowledgebase SET vision_generation = 18 WHERE id = ?", "kb1").Error; err != nil {
				t.Error(err)
			}
		}
	})
	vision := &fakeVision{events: &[]string{}, names: []string{"kb1-page-1"}}
	if err := (EnginePurger{DB: db, Engine: &purgeEngine{}, Objects: &purgeStorage{}, Vision: vision}).PurgeDocument(context.Background(), "t1", "kb1", "doc-1"); err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(vision.readAt, []int64{17}) || !reflect.DeepEqual(vision.deletedAt, []int64{17}) {
		t.Fatalf("image ids read at %v, points deleted at %v; want both at 17", vision.readAt, vision.deletedAt)
	}
	if reads() != 1 {
		t.Fatalf("knowledgebase read %d times; want one generation read", reads())
	}
	// One statement, the id bound (never a raw string id).
	if want := "SELECT `vision_generation` FROM `knowledgebase` WHERE id = ? LIMIT 1"; statement != want {
		t.Fatalf("generation read %q; want %q", statement, want)
	}
}

// E8 and E8b: without the dataset's row, or with a failed generation read,
// the purge fails before the token bump and before any delete.
func TestPurgeDocumentFailsClosedWithoutTheGeneration(t *testing.T) {
	injected := errors.New("injected knowledgebase read failure")
	for name, setup := range map[string]func(t *testing.T, db *gorm.DB){
		"no row": func(t *testing.T, db *gorm.DB) {
			if err := db.AutoMigrate(&entity.Knowledgebase{}); err != nil {
				t.Fatal(err)
			}
		},
		"read error": func(t *testing.T, db *gorm.DB) {
			seedVisionKB(t, db, 17)
			name := "test:knowledgebase-fail:" + t.Name()
			if err := db.Callback().Query().Before("gorm:query").Register(name, func(tx *gorm.DB) {
				if tx.Statement.Table == "knowledgebase" {
					_ = tx.AddError(injected)
				}
			}); err != nil {
				t.Fatal(err)
			}
			t.Cleanup(func() { _ = db.Callback().Query().Remove(name) })
		},
	} {
		t.Run(name, func(t *testing.T) {
			db := purgeDB(t)
			setup(t, db)
			var events []string
			vision := &fakeVision{events: &events, names: []string{"kb1-page-1"}}
			store := &purgeStorage{}
			eng := &purgeEngine{chunks: []map[string]any{{"img_id": "kb1-chunk-a"}}}
			err := (EnginePurger{DB: db, Engine: eng, Objects: store, Vision: vision}).PurgeDocument(context.Background(), "t1", "kb1", "doc-1")
			if err == nil {
				t.Fatal("the purge succeeded without the dataset's vision generation")
			}
			if name == "read error" && !errors.Is(err, injected) {
				t.Fatalf("error %v; want the read error", err)
			}
			if len(events) != 0 || len(store.removed) != 0 || len(eng.deleted) != 0 || len(eng.metadata) != 0 {
				t.Fatalf("vision %v, removed %v, text %v, metadata %v; want nothing changed", events, store.removed, eng.deleted, eng.metadata)
			}
			if purgeToken(t, db, "kb1") != "" || purgeOpen(t, db, "doc-1") {
				t.Fatal("the token moved before the generation was read")
			}
		})
	}
}

// E9: without a vision store the purge reads no generation (the table does
// not even exist here), as before.
func TestPurgeDocumentWithoutVisionReadsNoGeneration(t *testing.T) {
	db := purgeDB(t)
	reads := onKnowledgebaseRead(t, db, nil)
	if err := (EnginePurger{DB: db, Engine: &purgeEngine{}, Objects: &purgeStorage{}}).PurgeDocument(context.Background(), "t1", "kb1", "doc-1"); err != nil {
		t.Fatal(err)
	}
	if reads() != 0 {
		t.Fatalf("knowledgebase read %d times without a vision store", reads())
	}
}

// visionServer is a Qdrant answering exists true, the listed collections and
// the writes, failing what fail names (a method and path, or "list").
type visionServer struct {
	mu     sync.Mutex
	calls  []string
	listed []string
	fail   map[string]bool
	// onList runs inside the listing request.
	onList func()
}

func (s *visionServer) client(t *testing.T) *qdrant.Client {
	t.Helper()
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		s.mu.Lock()
		call := r.Method + " " + r.URL.Path
		s.calls = append(s.calls, call)
		fail, onList := s.fail[call], s.onList
		s.mu.Unlock()
		if fail {
			http.Error(w, "down", http.StatusInternalServerError)
			return
		}
		var result any = true
		switch {
		case call == "GET /collections":
			if onList != nil {
				onList()
			}
			names := []any{}
			for _, name := range s.listed {
				names = append(names, map[string]any{"name": name})
			}
			result = map[string]any{"collections": names}
		case strings.HasSuffix(r.URL.Path, "/exists"):
			result = map[string]any{"exists": true}
		case strings.HasSuffix(r.URL.Path, "/points/scroll"):
			result = map[string]any{"points": []any{}, "next_page_offset": nil}
		}
		_ = json.NewEncoder(w).Encode(map[string]any{"status": "ok", "result": result})
	}))
	t.Cleanup(server.Close)
	client, err := qdrant.NewClient(server.URL, nil)
	if err != nil {
		t.Fatal(err)
	}
	return client
}

func (s *visionServer) requests() []string {
	s.mu.Lock()
	defer s.mu.Unlock()
	return append([]string(nil), s.calls...)
}

// E10 and E10b: availability passes the row's generation; no profile is no
// call; a failed read is returned before any call.
func TestVisionAvailabilityTakesTheRowsGeneration(t *testing.T) {
	forkProfileDB(t)
	if err := dao.DB.Model(&entity.Knowledgebase{}).Where("id = ?", "kb1").Update("vision_generation", 17).Error; err != nil {
		t.Fatal(err)
	}
	server := &visionServer{}
	eng := visionEngine{purgeEngine: &purgeEngine{}, client: server.client(t)}
	ctx := context.Background()
	if err := SetVisionDocAvailability(ctx, eng, "t1", "kb1", "doc-1", 0); err != nil {
		t.Fatal(err)
	}
	want := []string{
		"GET /collections/ragflow_t1_kb1_g17_vision/exists", "POST /collections/ragflow_t1_kb1_g17_vision/points/payload",
		"GET /collections/ragflow_t1_vision/exists", "POST /collections/ragflow_t1_vision/points/payload",
	}
	if got := server.requests(); !reflect.DeepEqual(got, want) {
		t.Fatalf("requests %v; want %v", got, want)
	}
	server.calls = nil
	if err := SetVisionDocAvailability(ctx, eng, "t1", "plain-kb", "doc-1", 0); err != nil || len(server.requests()) != 0 {
		t.Fatalf("no profile: %v, requests %v; want nil and none", err, server.requests())
	}
	injected := errors.New("injected profile read failure")
	name := "test:profile-fail:" + t.Name()
	if err := dao.DB.Callback().Query().Before("gorm:query").Register(name, func(tx *gorm.DB) { _ = tx.AddError(injected) }); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = dao.DB.Callback().Query().Remove(name) })
	if err := SetVisionDocAvailability(ctx, eng, "t1", "kb1", "doc-1", 0); !errors.Is(err, injected) || len(server.requests()) != 0 {
		t.Fatalf("read error: %v, requests %v; want the error and no request", err, server.requests())
	}
}

// 32-hex ids, as OwnsVisionCollection requires.
const (
	ownT  = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
	ownK  = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
	ownK2 = "cccccccccccccccccccccccccccccccc"
	ownT2 = "dddddddddddddddddddddddddddddddd"
)

func visionNameOf(t *testing.T, tenantID, kbID string, generation int64) string {
	t.Helper()
	name, err := qdrant.VisionName(tenantID, kbID, generation)
	if err != nil {
		t.Fatal(err)
	}
	return name
}

// ownedWorld lists the dataset's g0, g3, g17 and g18 collections, another
// dataset's g17, another tenant's g0 of the same dataset id, the legacy
// collection and a text collection; it returns the four own names sorted.
func ownedWorld(t *testing.T) (listed, own []string) {
	t.Helper()
	own = []string{visionNameOf(t, ownT, ownK, 17), visionNameOf(t, ownT, ownK, 18), visionNameOf(t, ownT, ownK, 3), visionNameOf(t, ownT, ownK, 0)}
	listed = []string{
		qdrant.LegacyVisionName(ownT), own[3], visionNameOf(t, ownT, ownK2, 17), own[2], "ragflow_" + ownT,
		own[1], visionNameOf(t, ownT2, ownK, 0), own[0],
	}
	return listed, own
}

func dropsOf(requests []string) []string {
	var drops []string
	for _, call := range requests {
		if name, ok := strings.CutPrefix(call, "DELETE /collections/"); ok {
			drops = append(drops, name)
		}
	}
	return drops
}

// E11, E12, E13: the dataset's collections of every generation are dropped in
// sorted order and nothing else; a failed drop is reported and the others
// still go; a failed listing drops nothing and is reported.
func TestDropDatasetVisionCollections(t *testing.T) {
	listed, own := ownedWorld(t)
	ctx := context.Background()
	t.Run("own names only, sorted", func(t *testing.T) {
		server := &visionServer{listed: listed}
		eng := visionEngine{purgeEngine: &purgeEngine{}, client: server.client(t)}
		if messages := DropDatasetVisionCollections(ctx, eng, ownT, ownK); len(messages) != 0 {
			t.Fatalf("messages %v", messages)
		}
		if got := dropsOf(server.requests()); !reflect.DeepEqual(got, own) {
			t.Fatalf("dropped %v; want %v", got, own)
		}
	})
	t.Run("first drop fails", func(t *testing.T) {
		server := &visionServer{listed: listed, fail: map[string]bool{"DELETE /collections/" + own[0]: true}}
		eng := visionEngine{purgeEngine: &purgeEngine{}, client: server.client(t)}
		messages := DropDatasetVisionCollections(ctx, eng, ownT, ownK)
		if got := dropsOf(server.requests()); !reflect.DeepEqual(got, own) {
			t.Fatalf("drop attempts %v; want every own name %v", got, own)
		}
		want := fmt.Sprintf("Vision collection %s of dataset %s was not dropped (", own[0], ownK)
		if len(messages) != 1 || !strings.HasPrefix(messages[0], want) || !strings.HasSuffix(messages[0], "); it stays orphaned") {
			t.Fatalf("messages %q; want one naming %s", messages, own[0])
		}
	})
	t.Run("listing fails", func(t *testing.T) {
		server := &visionServer{listed: listed, fail: map[string]bool{"GET /collections": true}}
		eng := visionEngine{purgeEngine: &purgeEngine{}, client: server.client(t)}
		messages := DropDatasetVisionCollections(ctx, eng, ownT, ownK)
		if got := dropsOf(server.requests()); len(got) != 0 {
			t.Fatalf("dropped %v after a failed listing", got)
		}
		want := fmt.Sprintf("Vision collections of dataset %s could not be listed (", ownK)
		if len(messages) != 1 || !strings.HasPrefix(messages[0], want) || !strings.HasSuffix(messages[0], "); they stay orphaned") {
			t.Fatalf("messages %q; want the listing message", messages)
		}
	})
	t.Run("no vision store", func(t *testing.T) {
		if messages := DropDatasetVisionCollections(ctx, nilStoreEngine{&purgeEngine{}}, ownT, ownK); messages != nil {
			t.Fatalf("messages %v without a vision store", messages)
		}
	})
}

// E21 (forkrun): the collections drop is gated on the vision store alone; a
// dataset without a fork profile (its row is gone after the commit) is
// listed. The legacy points delete (its profile gate is pinned by
// TestVisionAvailabilityAndDropGateOnForkProfileAndStore) neither lists nor
// drops a collection.
func TestDatasetVisionDeleteGates(t *testing.T) {
	forkProfileDB(t)
	ctx := context.Background()
	server := &visionServer{}
	eng := visionEngine{purgeEngine: &purgeEngine{}, client: server.client(t)}
	if messages := DropDatasetVisionCollections(ctx, eng, ownT, ownK); len(messages) != 0 || !reflect.DeepEqual(server.requests(), []string{"GET /collections"}) {
		t.Fatalf("no profile: messages %v, requests %v; want one listing", messages, server.requests())
	}
	server.calls = nil
	if err := DeleteDatasetLegacyVision(ctx, eng, "t1", "kb1"); err != nil || len(server.requests()) == 0 {
		t.Fatalf("legacy delete of a fork dataset: %v, requests %v", err, server.requests())
	}
	for _, call := range server.requests() {
		if strings.HasPrefix(call, "DELETE ") || call == "GET /collections" {
			t.Fatalf("the legacy points delete sent %s", call)
		}
	}
}
