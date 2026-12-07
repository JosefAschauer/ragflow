package admin

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"net/http/httptest"
	"reflect"
	"slices"
	"strings"
	"sync"
	"testing"

	"ragflow/internal/engine/qdrant"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/testutil"

	"gorm.io/gorm"
)

type qdrantVisionDeletionEngine struct {
	qdrantDeletionEngine
	client *qdrant.Client
}

func (e *qdrantVisionDeletionEngine) VisionStore() *qdrant.Client { return e.client }

// 32-hex ids, as qdrant.OwnsVisionCollection requires (sol r2 U6-R2-04): the
// user (and its owned tenant), its owned dataset, a team tenant and the
// dataset the user created there, and another dataset of the team.
const (
	visionUser      = "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee"
	visionOwnKB     = "ffffffffffffffffffffffffffffffff"
	visionTeam      = "11111111111111111111111111111111"
	visionTeamKB    = "22222222222222222222222222222222"
	visionTeamOther = "33333333333333333333333333333333"
)

func userVisionName(t *testing.T, tenantID, kbID string, generation int64) string {
	t.Helper()
	name, err := qdrant.VisionName(tenantID, kbID, generation)
	if err != nil {
		t.Fatal(err)
	}
	return name
}

// userVisionWorld is a Qdrant holding the owned dataset's g0 and g2
// collections, the team dataset's g0, another team dataset's g0 and both
// legacy collections, each with one point of the user's dataset. Each request
// is logged with whether the user row existed when it arrived ("row" or
// "gone").
type userVisionWorld struct {
	db            *gorm.DB
	mu            sync.Mutex
	calls         []string
	legacyDeletes map[string]string // legacy collection -> request body
	legacyPoints  map[string]bool
	listed        []string
	fail          map[string]bool
}

func (w *userVisionWorld) serve(rw http.ResponseWriter, r *http.Request) {
	call := r.Method + " " + r.URL.Path
	var n int64
	state := "row"
	if err := w.db.Model(&entity.User{}).Where("id = ?", visionUser).Count(&n).Error; err != nil {
		state = "unknown"
	} else if n == 0 {
		state = "gone"
	}
	w.mu.Lock()
	w.calls = append(w.calls, call+" "+state)
	fail := w.fail[call]
	w.mu.Unlock()
	if fail {
		http.Error(rw, "down", http.StatusInternalServerError)
		return
	}
	var result any = true
	switch {
	case call == "GET /collections":
		names := []any{}
		for _, name := range w.listed {
			names = append(names, map[string]any{"name": name})
		}
		result = map[string]any{"collections": names}
	case strings.HasSuffix(r.URL.Path, "/exists"):
		result = map[string]any{"exists": true}
	case strings.HasSuffix(r.URL.Path, "/points/scroll"):
		points := []any{}
		w.mu.Lock()
		for legacy, present := range w.legacyPoints {
			if present && strings.Contains(r.URL.Path, "/"+legacy+"/") {
				points = append(points, map[string]any{"id": "legacy-" + legacy, "payload": map[string]any{}})
			}
		}
		w.mu.Unlock()
		result = map[string]any{"points": points, "next_page_offset": nil}
	case strings.HasSuffix(r.URL.Path, "/points/delete"):
		body, _ := io.ReadAll(r.Body)
		w.mu.Lock()
		for legacy := range w.legacyPoints {
			if strings.Contains(r.URL.Path, "/"+legacy+"/") {
				w.legacyDeletes[legacy] = string(body)
				w.legacyPoints[legacy] = false
			}
		}
		w.mu.Unlock()
	}
	_ = json.NewEncoder(rw).Encode(map[string]any{"status": "ok", "result": result})
}

func (w *userVisionWorld) log() []string {
	w.mu.Lock()
	defer w.mu.Unlock()
	return append([]string(nil), w.calls...)
}

func (w *userVisionWorld) drops() []string {
	var out []string
	for _, call := range w.log() {
		if rest, ok := strings.CutPrefix(call, "DELETE /collections/"); ok {
			out = append(out, rest)
		}
	}
	return out
}

// userVisionFixture seeds the user with its owned fork dataset and the fork
// dataset it created in the team tenant, and returns the service on the
// world's vision store.
func userVisionFixture(t *testing.T) (*Service, *gorm.DB, *userVisionWorld) {
	t.Helper()
	db := setupUserDeletionDB(t)
	for _, q := range [][]interface{}{
		{"INSERT INTO user (id, email, nickname, is_active, is_authenticated, is_anonymous) VALUES (?, ?, ?, ?, ?, ?)", visionUser, "user@example.com", "User", "0", "1", "0"},
		{"INSERT INTO tenant (id, parser_ids) VALUES (?, ?)", visionUser, "general"},
		{"INSERT INTO user_tenant (id, user_id, tenant_id, role, invited_by) VALUES (?, ?, ?, ?, ?)", "owner", visionUser, visionUser, "owner", visionUser},
		{"INSERT INTO knowledgebase (id, tenant_id, name, embd_id, permission, created_by, parser_id) VALUES (?, ?, ?, ?, ?, ?, ?)", visionOwnKB, visionUser, "Own", "embd", "me", visionUser, "general"},
		{"INSERT INTO fork_dataset_profile (kb_id, profile) VALUES (?, ?)", visionOwnKB, entity.ForkProfileV1},
		{"INSERT INTO knowledgebase (id, tenant_id, name, embd_id, permission, created_by, parser_id) VALUES (?, ?, ?, ?, ?, ?, ?)", visionTeamKB, visionTeam, "Team", "embd", "team", visionUser, "general"},
		{"INSERT INTO fork_dataset_profile (kb_id, profile) VALUES (?, ?)", visionTeamKB, entity.ForkProfileV1},
	} {
		if err := db.Exec(q[0].(string), q[1:]...).Error; err != nil {
			t.Fatal(err)
		}
	}
	ownLegacy, teamLegacy := qdrant.LegacyVisionName(visionUser), qdrant.LegacyVisionName(visionTeam)
	world := &userVisionWorld{db: db, legacyDeletes: map[string]string{}, fail: map[string]bool{},
		legacyPoints: map[string]bool{ownLegacy: true, teamLegacy: true},
		listed: []string{
			userVisionName(t, visionUser, visionOwnKB, 0), userVisionName(t, visionUser, visionOwnKB, 2),
			userVisionName(t, visionTeam, visionTeamKB, 0), userVisionName(t, visionTeam, visionTeamOther, 0),
			ownLegacy, teamLegacy,
		}}
	server := httptest.NewServer(http.HandlerFunc(world.serve))
	t.Cleanup(server.Close)
	client, err := qdrant.NewClient(server.URL, nil)
	if err != nil {
		t.Fatal(err)
	}
	service := NewService()
	service.deleteEngine = &qdrantVisionDeletionEngine{client: client}
	service.deleteStorage = &deletionStorage{}
	return service, db, world
}

// TestDeleteUserDropsOwnedDatasetVision pins L27 and P-RC267 D7 for admin user
// deletion (E17): an owned or other-tenant fork-profile dataset's legacy
// points are deleted by kb_id before the row transaction; after the commit
// every collection each dataset owns is dropped, and nothing else (another
// team dataset's collection, the shared legacy collections).
func TestDeleteUserDropsOwnedDatasetVision(t *testing.T) {
	service, _, world := userVisionFixture(t)
	result, err := service.DeleteUser(t.Context(), "user@example.com")
	if err != nil {
		t.Fatalf("DeleteUser: %v", err)
	}
	for _, line := range result.DeletedDetails {
		if strings.Contains(line, "Warning") {
			t.Fatalf("details %v; want no warning", result.DeletedDetails)
		}
	}
	want := []string{
		userVisionName(t, visionUser, visionOwnKB, 2) + " gone", userVisionName(t, visionUser, visionOwnKB, 0) + " gone",
		userVisionName(t, visionTeam, visionTeamKB, 0) + " gone",
	}
	got := world.drops()
	slices.Sort(got)
	slices.Sort(want)
	if !reflect.DeepEqual(got, want) {
		t.Fatalf("drops %v; want %v; log %v", got, want, world.log())
	}
	for legacy, kb := range map[string]string{qdrant.LegacyVisionName(visionUser): visionOwnKB, qdrant.LegacyVisionName(visionTeam): visionTeamKB} {
		body := world.legacyDeletes[legacy]
		if !strings.Contains(body, `"key":"kb_id"`) || !strings.Contains(body, kb) || !strings.Contains(body, "legacy-"+legacy) {
			t.Fatalf("legacy delete on %s = %q; want the %s filter and the scrolled point", legacy, body, kb)
		}
		if !slices.Contains(world.log(), "POST /collections/"+legacy+"/points/delete row") {
			t.Fatalf("the legacy points delete on %s must run before the row transaction: %v", legacy, world.log())
		}
	}
}

// E17 (failure): a post-commit drop or listing failure is a warning line in
// DeletedDetails; the user stays deleted.
func TestDeleteUserReportsVisionDropFailures(t *testing.T) {
	for name, c := range map[string]struct {
		fail func(t *testing.T) string
		want func(t *testing.T) string
	}{
		"drop": {
			func(t *testing.T) string {
				return "DELETE /collections/" + userVisionName(t, visionUser, visionOwnKB, 2)
			},
			func(t *testing.T) string {
				return "- Warning: Vision collection " + userVisionName(t, visionUser, visionOwnKB, 2) + " of dataset " + visionOwnKB + " was not dropped ("
			}},
		"listing": {
			func(*testing.T) string { return "GET /collections" },
			func(*testing.T) string { return "- Warning: Vision collections of dataset " },
		},
	} {
		t.Run(name, func(t *testing.T) {
			service, db, world := userVisionFixture(t)
			world.fail[c.fail(t)] = true
			result, err := service.DeleteUser(t.Context(), "user@example.com")
			if err != nil {
				t.Fatalf("DeleteUser: %v", err)
			}
			warnings := 0
			for _, line := range result.DeletedDetails {
				if strings.HasPrefix(line, c.want(t)) {
					warnings++
				}
			}
			if warnings != 1 {
				t.Fatalf("details %v; want one warning starting %q", result.DeletedDetails, c.want(t))
			}
			var n int64
			if err := db.Model(&entity.User{}).Where("id = ?", visionUser).Count(&n).Error; err != nil || n != 0 {
				t.Fatalf("user rows %d, %v; want deleted", n, err)
			}
		})
	}
}

// E15u: a failed row transaction lists and drops no collection.
func TestDeleteUserFailedRowsDropNoCollection(t *testing.T) {
	service, db, world := userVisionFixture(t)
	const name = "test:fail-user-delete"
	if err := db.Callback().Delete().Before("gorm:delete").Register(name, func(tx *gorm.DB) {
		if tx.Statement.Table == "user" {
			_ = tx.AddError(errors.New("injected user delete failure"))
		}
	}); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = db.Callback().Delete().Remove(name) })
	if _, err := service.DeleteUser(t.Context(), "user@example.com"); err == nil {
		t.Fatal("the row transaction did not fail")
	}
	if slices.ContainsFunc(world.log(), func(call string) bool { return strings.HasPrefix(call, "GET /collections ") }) || len(world.drops()) != 0 {
		t.Fatalf("collections listed or dropped without a commit: %v", world.log())
	}
}

// U6-R2-03: with the request context cancelled the moment the row
// transaction has committed, before the post-commit drops start, every drop
// still runs (the drops detach from the request).
func TestDeleteUserDropsAfterTheCommitUnderACancelledRequest(t *testing.T) {
	service, db, world := userVisionFixture(t)
	ctx, cancel := context.WithCancel(t.Context())
	defer cancel()
	testutil.CancelAtCommit(t, db, "DELETE FROM `user` ", cancel)
	result, err := service.DeleteUser(ctx, "user@example.com")
	if err != nil {
		t.Fatalf("DeleteUser: %v", err)
	}
	if ctx.Err() == nil {
		t.Fatal("the row transaction's commit did not cancel the request")
	}
	if got := world.drops(); len(got) != 3 {
		t.Fatalf("drops %v after the request was cancelled; want the three own collections; details %v", got, result.DeletedDetails)
	}
}
