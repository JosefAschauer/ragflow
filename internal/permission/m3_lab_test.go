//go:build !ee

package permission

// Lab pins for M3 (WP17 U4; PLAN §1 D8, §8 RV-3): the owner of a dataset or
// document keeps owner access only while it holds a TenantMember membership in
// the resource's tenant, both by id (resolveResourceForUser) and in the CE
// dataset listing scope (communityPolicy.QueryScope).
//
// Shape table (rows) against the pins (cells):
//
//	shape               | M3-a | M3-a-team | M3-w | M3-b | M3-c | M3-parity | M3-ctl | M3-err
//	s1 no user_tenant   |  x   |     x     |  x   |  x   |  x   |     x     |        |
//	s2 status invalid   |  x   |     x     |  x   |  x   |  x   |     x     |        |
//	s3 role invite      |  x   |     x     |  x   |  x   |  x   |     x     |        |
//	s4 feature-role id  |  x   |     x     |  x   |  x   |  x   |     x     |        |
//	ctl role owner      |      |           |      |      |      |     x     |   x    |
//	ctl role admin      |      |           |      |      |      |     x     |   x    |
//	ctl role normal     |      |           |      |      |      |     x     |   x    |   x
//
// The feature-role id of s4 is not a tenant role in the !ee build
// (isTenantRoleID returns false), so this file carries the !ee tag.

import (
	"context"
	"errors"
	"net/url"
	"testing"

	"ragflow/internal/entity"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"
)

const m3Tenant = "m3-tenant"

type m3Shape struct {
	name   string
	userID string
}

// m3LeftShapes are the four ways a creator can have left the tenant. Each user
// owns a private and a team dataset and created one document in the tenant
// owner's private dataset.
var m3LeftShapes = []m3Shape{
	{name: "s1-no-row", userID: "left-no-row"},
	{name: "s2-status-invalid", userID: "left-invalid"},
	{name: "s3-role-invite", userID: "left-invite"},
	{name: "s4-feature-role-id", userID: "left-feature-role"},
}

// m3Controls are current members; each owns one private dataset.
var m3Controls = []m3Shape{
	{name: "ctl-owner", userID: "m3-tenant-owner"},
	{name: "ctl-admin", userID: "m3-admin"},
	{name: "ctl-normal", userID: "m3-normal"},
}

const m3HostPrivate = "host-private"

func m3PrivateDataset(userID string) string { return userID + "-private" }
func m3TeamDataset(userID string) string    { return userID + "-team" }
func m3Document(userID string) string       { return userID + "-doc" }

func openM3Fixture(t *testing.T) *gorm.DB {
	t.Helper()
	db, err := gorm.Open(sqlite.Open("file:"+url.QueryEscape(t.Name())+"?mode=memory&cache=shared"), &gorm.Config{})
	if err != nil {
		t.Fatalf("open sqlite: %v", err)
	}
	if err := db.AutoMigrate(&entity.Knowledgebase{}, &entity.Document{}, &entity.UserTenant{}); err != nil {
		t.Fatalf("migrate permission tables: %v", err)
	}
	valid := string(entity.StatusValid)
	invalid := string(entity.StatusInvalid)
	memberships := []entity.UserTenant{
		{ID: "m3-owner-row", UserID: "m3-tenant-owner", TenantID: m3Tenant, Role: string(RoleOwner), Status: &valid},
		{ID: "m3-admin-row", UserID: "m3-admin", TenantID: m3Tenant, Role: string(RoleAdmin), Status: &valid},
		{ID: "m3-normal-row", UserID: "m3-normal", TenantID: m3Tenant, Role: string(RoleNormal), Status: &valid},
		// s1 has no row at all.
		{ID: "m3-invalid-row", UserID: "left-invalid", TenantID: m3Tenant, Role: string(RoleNormal), Status: &invalid},
		{ID: "m3-invite-row", UserID: "left-invite", TenantID: m3Tenant, Role: "invite", Status: &valid},
		{ID: "m3-feature-row", UserID: "left-feature-role", TenantID: m3Tenant, Role: "feature-role-0001", Status: &valid},
	}
	for i := range memberships {
		if err := db.Create(&memberships[i]).Error; err != nil {
			t.Fatalf("create membership %q: %v", memberships[i].ID, err)
		}
	}
	datasets := []entity.Knowledgebase{
		{ID: m3HostPrivate, UserID: "m3-tenant-owner", CreatedBy: "m3-tenant-owner", TenantID: m3Tenant, Permission: string(entity.TenantPermissionMe), Status: &valid},
	}
	for _, shape := range append(append([]m3Shape{}, m3LeftShapes...), m3Controls...) {
		datasets = append(datasets, entity.Knowledgebase{
			ID: m3PrivateDataset(shape.userID), UserID: shape.userID, CreatedBy: shape.userID, TenantID: m3Tenant,
			Permission: string(entity.TenantPermissionMe), Status: &valid,
		})
	}
	for _, shape := range m3LeftShapes {
		datasets = append(datasets, entity.Knowledgebase{
			ID: m3TeamDataset(shape.userID), UserID: shape.userID, CreatedBy: shape.userID, TenantID: m3Tenant,
			Permission: string(entity.TenantPermissionTeam), Status: &valid,
		})
	}
	for i := range datasets {
		if err := db.Create(&datasets[i]).Error; err != nil {
			t.Fatalf("create dataset %q: %v", datasets[i].ID, err)
		}
	}
	var documents []entity.Document
	for _, shape := range append(append([]m3Shape{}, m3LeftShapes...), m3Controls...) {
		documents = append(documents, entity.Document{
			ID: m3Document(shape.userID), KbID: m3HostPrivate, UserID: shape.userID, CreatedBy: shape.userID,
			Status: &valid, ParserConfig: entity.JSONMap{},
		})
	}
	for i := range documents {
		if err := db.Create(&documents[i]).Error; err != nil {
			t.Fatalf("create document %q: %v", documents[i].ID, err)
		}
	}
	return db
}

func m3AllDatasetIDs(t *testing.T, db *gorm.DB) []string {
	t.Helper()
	var ids []string
	if err := db.Model(&entity.Knowledgebase{}).Order("id").Pluck("id", &ids).Error; err != nil {
		t.Fatalf("list fixture datasets: %v", err)
	}
	return ids
}

// m3ScopedDatasetIDs runs the CE dataset read scope as SQL, through the
// community policy itself, so a fallback to the id-list path cannot hide it.
func m3ScopedDatasetIDs(t *testing.T, db *gorm.DB, userID string) map[string]bool {
	t.Helper()
	policy := &communityPolicy{source: &databaseSource{db: db}}
	scope, supported, err := policy.QueryScope(WithIdentity(context.Background(), userID, m3Tenant), ScopeQuery{Kind: ResourceKindDataset, Operation: OperationRead})
	if err != nil {
		t.Fatalf("QueryScope(dataset read) for %s: %v", userID, err)
	}
	if !supported {
		t.Fatalf("QueryScope(dataset read) for %s is not supported by the community policy", userID)
	}
	var ids []string
	if err := scope.Apply(db.Model(&entity.Knowledgebase{})).Order("knowledgebase.id").Pluck("knowledgebase.id", &ids).Error; err != nil {
		t.Fatalf("query scoped datasets for %s: %v", userID, err)
	}
	out := make(map[string]bool, len(ids))
	for _, id := range ids {
		out[id] = true
	}
	return out
}

// m3Allowed reports a by-id decision; any error other than a permission denial fails the test.
func m3Allowed(t *testing.T, checker *Checker, userID string, ref ResourceRef, operation Operation) bool {
	t.Helper()
	err := checker.CheckResource(WithIdentity(context.Background(), userID, m3Tenant), ref, operation)
	if err == nil {
		return true
	}
	if !errors.Is(err, ErrPermissionDenied) {
		t.Errorf("CheckResource(%s %s, %s) for %s error = %v, want nil or permission denied", ref.Kind, ref.ID, operation, userID, err)
	}
	return false
}

func m3WantDenied(t *testing.T, checker *Checker, userID string, ref ResourceRef, operation Operation) {
	t.Helper()
	err := checker.CheckResource(WithIdentity(context.Background(), userID, m3Tenant), ref, operation)
	if !errors.Is(err, ErrPermissionDenied) {
		t.Errorf("CheckResource(%s %s, %s) for %s error = %v, want permission denied", ref.Kind, ref.ID, operation, userID, err)
	}
}

// M3-a: a creator who left reads their own private dataset by id.
func TestM3LeftCreatorPrivateDatasetDeniedByID(t *testing.T) {
	db := openM3Fixture(t)
	checker := newCommunityDatabaseChecker(db)
	for _, shape := range m3LeftShapes {
		t.Run(shape.name, func(t *testing.T) {
			m3WantDenied(t, checker, shape.userID, ResourceRef{Kind: ResourceKindDataset, ID: m3PrivateDataset(shape.userID)}, OperationRead)
		})
	}
}

// M3-a-team: the same for their own team dataset.
func TestM3LeftCreatorTeamDatasetDeniedByID(t *testing.T) {
	db := openM3Fixture(t)
	checker := newCommunityDatabaseChecker(db)
	for _, shape := range m3LeftShapes {
		t.Run(shape.name, func(t *testing.T) {
			m3WantDenied(t, checker, shape.userID, ResourceRef{Kind: ResourceKindDataset, ID: m3TeamDataset(shape.userID)}, OperationRead)
		})
	}
}

// M3-w: the creator who left cannot update their own datasets.
func TestM3LeftCreatorCannotUpdateOwnDatasets(t *testing.T) {
	db := openM3Fixture(t)
	checker := newCommunityDatabaseChecker(db)
	for _, shape := range m3LeftShapes {
		t.Run(shape.name, func(t *testing.T) {
			m3WantDenied(t, checker, shape.userID, ResourceRef{Kind: ResourceKindDataset, ID: m3PrivateDataset(shape.userID)}, OperationUpdate)
			m3WantDenied(t, checker, shape.userID, ResourceRef{Kind: ResourceKindDataset, ID: m3TeamDataset(shape.userID)}, OperationUpdate)
		})
	}
}

// M3-b: the dataset read scope, run as SQL, lists neither dataset of a creator who left.
func TestM3LeftCreatorDatasetsExcludedFromQueryScope(t *testing.T) {
	db := openM3Fixture(t)
	for _, shape := range m3LeftShapes {
		t.Run(shape.name, func(t *testing.T) {
			scoped := m3ScopedDatasetIDs(t, db, shape.userID)
			for _, id := range []string{m3PrivateDataset(shape.userID), m3TeamDataset(shape.userID)} {
				if scoped[id] {
					t.Errorf("QueryScope(dataset read) for %s lists %s, want it excluded", shape.userID, id)
				}
			}
		})
	}
}

// M3-c: a document created by a user who left, inside another owner's private
// dataset of the tenant, is denied by id (the permission layer does not check
// the parent dataset, so only the owner gate decides).
func TestM3LeftCreatorDocumentInOtherPrivateDatasetDenied(t *testing.T) {
	db := openM3Fixture(t)
	checker := newCommunityDatabaseChecker(db)
	for _, shape := range m3LeftShapes {
		t.Run(shape.name, func(t *testing.T) {
			m3WantDenied(t, checker, shape.userID, ResourceRef{Kind: ResourceKindDocument, ID: m3Document(shape.userID)}, OperationRead)
		})
	}
}

// M3-parity: for every shape and every dataset of the tenant, the by-id read
// decision and the listing scope agree.
func TestM3ByIDAndQueryScopeAgree(t *testing.T) {
	db := openM3Fixture(t)
	checker := newCommunityDatabaseChecker(db)
	allIDs := m3AllDatasetIDs(t, db)
	for _, shape := range append(append([]m3Shape{}, m3LeftShapes...), m3Controls...) {
		t.Run(shape.name, func(t *testing.T) {
			scoped := m3ScopedDatasetIDs(t, db, shape.userID)
			for _, id := range allIDs {
				byID := m3Allowed(t, checker, shape.userID, ResourceRef{Kind: ResourceKindDataset, ID: id}, OperationRead)
				if byID != scoped[id] {
					t.Errorf("%s dataset %s: by-id allowed = %v, QueryScope lists = %v", shape.userID, id, byID, scoped[id])
				}
			}
		})
	}
}

// M3-ctl: a current member (owner, admin, normal) keeps owner access to their
// private dataset for every operation, and it is listed. The private dataset is
// used so that the tenant arm cannot grant the same access.
func TestM3MemberCreatorKeepsOwnerAccess(t *testing.T) {
	db := openM3Fixture(t)
	checker := newCommunityDatabaseChecker(db)
	operations := []Operation{OperationRead, OperationCreate, OperationUpdate, OperationDelete, OperationDeleteContent, OperationShare, OperationRun, OperationUse}
	for _, shape := range m3Controls {
		t.Run(shape.name, func(t *testing.T) {
			ctx := WithIdentity(context.Background(), shape.userID, m3Tenant)
			ref := ResourceRef{Kind: ResourceKindDataset, ID: m3PrivateDataset(shape.userID)}
			for _, operation := range operations {
				if err := checker.CheckResource(ctx, ref, operation); err != nil {
					t.Errorf("CheckResource(%s, %s) for %s error = %v, want nil", ref.ID, operation, shape.userID, err)
				}
			}
			documentRef := ResourceRef{Kind: ResourceKindDocument, ID: m3Document(shape.userID)}
			if err := checker.CheckResource(ctx, documentRef, OperationRead); err != nil {
				t.Errorf("CheckResource(%s, read) for %s error = %v, want nil", documentRef.ID, shape.userID, err)
			}
			if !m3ScopedDatasetIDs(t, db, shape.userID)[ref.ID] {
				t.Errorf("QueryScope(dataset read) for %s does not list %s", shape.userID, ref.ID)
			}
		})
	}
}

// M3-err: a membership read error on the owner path is returned, not mapped
// to a denial. The error is injected on the single-row membership read only
// (GetMembership's First into *entity.UserTenant); the tenant-owner lookup of
// the resource load reads into a slice and is left alone.
func TestM3OwnerMembershipReadErrorIsReturned(t *testing.T) {
	db := openM3Fixture(t)
	injected := errors.New("m3 membership read unavailable")
	fired := 0
	if err := db.Callback().Query().Before("gorm:query").Register("m3:membership_error", func(tx *gorm.DB) {
		if _, single := tx.Statement.Dest.(*entity.UserTenant); single {
			fired++
			tx.AddError(injected)
		}
	}); err != nil {
		t.Fatal(err)
	}
	checker := newCommunityDatabaseChecker(db)
	userID := "m3-normal"
	err := checker.CheckResource(WithIdentity(context.Background(), userID, m3Tenant), ResourceRef{Kind: ResourceKindDataset, ID: m3PrivateDataset(userID)}, OperationRead)
	if !errors.Is(err, injected) {
		t.Fatalf("CheckResource(own private dataset) with a failing membership read error = %v, want %v", err, injected)
	}
	if fired == 0 {
		t.Fatalf("membership read injector never fired")
	}
}
