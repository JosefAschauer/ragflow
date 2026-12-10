package service

import (
	"context"
	"errors"
	"slices"
	"testing"

	"ragflow/internal/dao"
	"ragflow/internal/entity"
)

// profileSeeingEngine records, at each per-dataset drop, whether the
// dataset's profile row still exists: the qdrant router reads that row at
// call time to pick the surface.
type profileSeeingEngine struct {
	qdrantDeletionEngine
	profileAtDrop map[string]bool
}

func (e *profileSeeingEngine) DropChunkStore(ctx context.Context, name, datasetID string) error {
	// The first drop is the one before the rows go; the drop after the
	// commit (dropDatasetStoresAfterDelete) is the upstream store's.
	if _, seen := e.profileAtDrop[datasetID]; !seen {
		var n int64
		dao.DB.Model(&entity.ForkDatasetProfile{}).Where("kb_id = ?", datasetID).Count(&n)
		e.profileAtDrop[datasetID] = n == 1
	}
	return e.qdrantDeletionEngine.DropChunkStore(ctx, name, datasetID)
}

// R8: admin user delete drops a fork dataset's store while its profile row
// still exists, so the router sends the drop to the bounded engine.
func TestDeleteUserDropsBeforeTheProfileRowGoes(t *testing.T) {
	db := setupUserDeletionDB(t)
	for _, q := range [][]interface{}{
		{"INSERT INTO user (id, email, nickname, is_active, is_authenticated, is_anonymous) VALUES (?, ?, ?, ?, ?, ?)", "user-1", "user@example.com", "User", "0", "1", "0"},
		{"INSERT INTO tenant (id, parser_ids) VALUES (?, ?)", "user-1", "general"},
		{"INSERT INTO user_tenant (id, user_id, tenant_id, role, invited_by) VALUES (?, ?, ?, ?, ?)", "owner", "user-1", "user-1", "owner", "user-1"},
		{"INSERT INTO knowledgebase (id, tenant_id, name, embd_id, permission, created_by, parser_id) VALUES (?, ?, ?, ?, ?, ?, ?)", "own-kb", "user-1", "Own", "embd", "me", "user-1", "general"},
		{"INSERT INTO fork_dataset_profile (kb_id, profile) VALUES (?, ?)", "own-kb", entity.ForkProfileV1},
	} {
		if err := db.Exec(q[0].(string), q[1:]...).Error; err != nil {
			t.Fatal(err)
		}
	}
	docEngine := &profileSeeingEngine{profileAtDrop: map[string]bool{}}
	service := newUserDelete()
	service.deleteEngine = docEngine
	service.deleteStorage = &deletionStorage{}
	if _, err := service.DeleteUser(t.Context(), "user@example.com"); err != nil {
		t.Fatalf("DeleteUser: %v", err)
	}
	if seen, dropped := docEngine.profileAtDrop["own-kb"]; !dropped || !seen {
		t.Fatalf("drop of own-kb: called %v, profile row present %v; want the drop before the row delete", dropped, seen)
	}
}

// Review r1 finding 3: on qdrant, a dataset the user created in another
// tenant is dropped per dataset, so an upstream dataset's own collection goes
// with it (a kb_id delete would leave the empty collection).
func TestDeleteUserDropsOtherTenantDatasetsPerDataset(t *testing.T) {
	db := setupUserDeletionDB(t)
	for _, q := range [][]interface{}{
		{"INSERT INTO user (id, email, nickname, is_active, is_authenticated, is_anonymous) VALUES (?, ?, ?, ?, ?, ?)", "user-1", "user@example.com", "User", "0", "1", "0"},
		{"INSERT INTO tenant (id, parser_ids) VALUES (?, ?)", "user-1", "general"},
		{"INSERT INTO user_tenant (id, user_id, tenant_id, role, invited_by) VALUES (?, ?, ?, ?, ?)", "owner", "user-1", "user-1", "owner", "user-1"},
		{"INSERT INTO knowledgebase (id, tenant_id, name, embd_id, permission, created_by, parser_id) VALUES (?, ?, ?, ?, ?, ?, ?)", "team-kb", "team", "Team", "embd", "team", "user-1", "general"},
	} {
		if err := db.Exec(q[0].(string), q[1:]...).Error; err != nil {
			t.Fatal(err)
		}
	}
	docEngine := &qdrantDeletionEngine{}
	service := newUserDelete()
	service.deleteEngine = docEngine
	service.deleteStorage = &deletionStorage{}
	if _, err := service.DeleteUser(t.Context(), "user@example.com"); err != nil {
		t.Fatalf("DeleteUser: %v", err)
	}
	if !slices.Contains(docEngine.dropped, "ragflow_team|team-kb") {
		t.Fatalf("dropped = %v; want the other tenant's dataset dropped per dataset", docEngine.dropped)
	}
}

// recreatingEngine models each dataset's upstream collection: a concurrent
// writer recreates own-kb's collection right after its first drop, while the
// knowledgebase row still exists. failFrom fails drops from that one on.
type recreatingEngine struct {
	qdrantDeletionEngine
	exists   map[string]bool
	drops    map[string]int
	failFrom int
}

func (e *recreatingEngine) DropChunkStore(ctx context.Context, name, datasetID string) error {
	e.drops[datasetID]++
	if e.failFrom > 0 && e.drops[datasetID] >= e.failFrom {
		return errors.New("drop failed")
	}
	e.exists[datasetID] = false
	if datasetID == "own-kb" && e.drops[datasetID] == 1 {
		e.exists[datasetID] = true // a write in flight recreated and filled it
	}
	return e.qdrantDeletionEngine.DropChunkStore(ctx, name, datasetID)
}

func seedOwnUpstreamDataset(t *testing.T) {
	t.Helper()
	db := setupUserDeletionDB(t)
	for _, q := range [][]interface{}{
		{"INSERT INTO user (id, email, nickname, is_active, is_authenticated, is_anonymous) VALUES (?, ?, ?, ?, ?, ?)", "user-1", "user@example.com", "User", "0", "1", "0"},
		{"INSERT INTO tenant (id, parser_ids) VALUES (?, ?)", "user-1", "general"},
		{"INSERT INTO user_tenant (id, user_id, tenant_id, role, invited_by) VALUES (?, ?, ?, ?, ?)", "owner", "user-1", "user-1", "owner", "user-1"},
		{"INSERT INTO knowledgebase (id, tenant_id, name, embd_id, permission, created_by, parser_id) VALUES (?, ?, ?, ?, ?, ?, ?)", "own-kb", "user-1", "Own", "embd", "me", "user-1", "general"},
	} {
		if err := db.Exec(q[0].(string), q[1:]...).Error; err != nil {
			t.Fatal(err)
		}
	}
}

// Review r1 finding 2, user delete: the user's own upstream dataset, whose
// collection a concurrent writer recreates between the pre-transaction drop
// and the commit, is dropped again after the commit.
func TestDeleteUserDropsUpstreamStoresAgainAfterTheCommit(t *testing.T) {
	seedOwnUpstreamDataset(t)
	docEngine := &recreatingEngine{exists: map[string]bool{"own-kb": true}, drops: map[string]int{}}
	service := newUserDelete()
	service.deleteEngine = docEngine
	service.deleteStorage = &deletionStorage{}
	if _, err := service.DeleteUser(t.Context(), "user@example.com"); err != nil {
		t.Fatalf("DeleteUser: %v", err)
	}
	if docEngine.exists["own-kb"] || docEngine.drops["own-kb"] != 2 {
		t.Fatalf("own-kb collection exists %v after %d drops; want dropped again after the commit", docEngine.exists["own-kb"], docEngine.drops["own-kb"])
	}
}

// A failed drop after the commit is logged; the user delete stands.
func TestDeleteUserPostCommitDropFailureIsLogged(t *testing.T) {
	seedOwnUpstreamDataset(t)
	docEngine := &recreatingEngine{exists: map[string]bool{"own-kb": true}, drops: map[string]int{}, failFrom: 2}
	service := newUserDelete()
	service.deleteEngine = docEngine
	service.deleteStorage = &deletionStorage{}
	if _, err := service.DeleteUser(t.Context(), "user@example.com"); err != nil {
		t.Fatalf("DeleteUser = %v; want it to stand", err)
	}
	var n int64
	dao.DB.Model(&entity.Knowledgebase{}).Where("id = ?", "own-kb").Count(&n)
	if n != 0 || docEngine.drops["own-kb"] != 2 {
		t.Fatalf("knowledgebase rows %d, drops %d; want 0 and 2", n, docEngine.drops["own-kb"])
	}
}
