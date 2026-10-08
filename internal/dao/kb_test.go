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

package dao

import (
	"testing"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"

	"ragflow/internal/entity"
)

// setupKBTestDB initializes an in-memory SQLite database for KB DAO tests.
func setupKBTestDB(t *testing.T) *gorm.DB {
	t.Helper()

	db, err := gorm.Open(sqlite.Open(":memory:"), &gorm.Config{
		TranslateError: true,
	})
	if err != nil {
		t.Fatalf("failed to open sqlite: %v", err)
	}

	// Migrate knowledgebase table
	if err := db.AutoMigrate(&entity.Knowledgebase{}); err != nil {
		t.Fatalf("failed to migrate: %v", err)
	}
	if err := db.AutoMigrate(&entity.UserTenant{}); err != nil {
		t.Fatalf("failed to migrate user_tenant: %v", err)
	}
	if err := db.AutoMigrate(&entity.Tenant{}); err != nil {
		t.Fatalf("failed to migrate tenant: %v", err)
	}

	return db
}

func testKnowledgebase(t *testing.T, db *gorm.DB, id string, docNum, tokenNum, chunkNum int64) *entity.Knowledgebase {
	t.Helper()
	kb := &entity.Knowledgebase{
		ID:       id,
		TenantID: "tenant-1",
		Name:     "test-kb-" + id,
		EmbdID:   "embd-1",
		DocNum:   docNum,
		TokenNum: tokenNum,
		ChunkNum: chunkNum,
		Status:   stringPtr(string(entity.StatusValid)),
	}
	if err := db.Create(kb).Error; err != nil {
		t.Fatalf("failed to create test kb: %v", err)
	}
	return kb
}

func stringPtr(s string) *string {
	return &s
}

func createKBAccessFixture(t *testing.T, db *gorm.DB, id, permission, status string) {
	t.Helper()
	kb := &entity.Knowledgebase{ID: id, TenantID: "owner", CreatedBy: "owner", Name: id, EmbdID: "embd", Permission: permission, Status: stringPtr(status)}
	if err := db.Create(kb).Error; err != nil {
		t.Fatalf("failed to create KB: %v", err)
	}
}

func createUserTenant(t *testing.T, db *gorm.DB, userID, tenantID, status string) {
	t.Helper()
	createUserTenantWithRole(t, db, userID, tenantID, "normal", status)
}

func createUserTenantWithRole(t *testing.T, db *gorm.DB, userID, tenantID, role, status string) {
	t.Helper()
	row := &entity.UserTenant{ID: userID + "-" + tenantID, UserID: userID, TenantID: tenantID, Role: role, InvitedBy: "owner", Status: stringPtr(status)}
	if err := db.Create(row).Error; err != nil {
		t.Fatalf("failed to create user_tenant: %v", err)
	}
}

func createTenant(t *testing.T, db *gorm.DB, id, status string) {
	t.Helper()
	if err := db.Create(&entity.Tenant{ID: id, Status: stringPtr(status)}).Error; err != nil {
		t.Fatalf("failed to create tenant: %v", err)
	}
}

func TestKnowledgebaseDAO_Accessible(t *testing.T) {
	db := setupKBTestDB(t)
	dao := NewKnowledgebaseDAO()
	ctx := t.Context()

	createKBAccessFixture(t, db, "private", string(entity.TenantPermissionMe), string(entity.StatusValid))
	createKBAccessFixture(t, db, "team", string(entity.TenantPermissionTeam), string(entity.StatusValid))
	createKBAccessFixture(t, db, "unknown", "", string(entity.StatusValid))
	createKBAccessFixture(t, db, "invalid", string(entity.TenantPermissionTeam), string(entity.StatusInvalid))
	createTenant(t, db, "owner", string(entity.StatusValid))
	createUserTenant(t, db, "member", "owner", string(entity.StatusValid))
	createUserTenant(t, db, "revoked", "owner", string(entity.StatusInvalid))
	createUserTenantWithRole(t, db, "invited", "owner", "invite", string(entity.StatusValid))
	// A team dataset of a disabled tenant: its members keep a valid membership row.
	if err := db.Create(&entity.Knowledgebase{ID: "team-of-disabled", TenantID: "disabled", CreatedBy: "disabled", Name: "d", EmbdID: "embd",
		Permission: string(entity.TenantPermissionTeam), Status: stringPtr(string(entity.StatusValid))}).Error; err != nil {
		t.Fatal(err)
	}
	createTenant(t, db, "disabled", string(entity.StatusInvalid))
	createUserTenant(t, db, "member", "disabled", string(entity.StatusValid))

	tests := []struct {
		name, kbID, userID string
		want               bool
	}{
		{"owner private", "private", "owner", true},
		{"member private", "private", "member", false},
		{"member team", "team", "member", true},
		{"revoked member team", "team", "revoked", false},
		{"invited, not accepted, team", "team", "invited", false},
		{"member of a disabled tenant", "team-of-disabled", "member", false},
		{"unrelated team", "team", "other", false},
		{"member unknown permission", "unknown", "member", false},
		{"invalid KB", "invalid", "owner", false},
		{"missing KB", "missing", "owner", false},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			if got := dao.Accessible(ctx, db, tt.kbID, tt.userID); got != tt.want {
				t.Fatalf("Accessible(%q, %q) = %v, want %v", tt.kbID, tt.userID, got, tt.want)
			}
		})
	}
}

// AccessibleE returns a database error as an error; Accessible denies.
func TestKnowledgebaseDAO_AccessibleEReturnsDatabaseErrors(t *testing.T) {
	db := setupKBTestDB(t)
	dao := NewKnowledgebaseDAO()
	createKBAccessFixture(t, db, "private", string(entity.TenantPermissionMe), string(entity.StatusValid))
	if ok, err := dao.AccessibleE(t.Context(), db, "private", "owner"); !ok || err != nil {
		t.Fatalf("owner: %v %v", ok, err)
	}
	if ok, err := dao.AccessibleE(t.Context(), db, "missing", "owner"); ok || err != nil {
		t.Fatalf("missing KB is a denial: %v %v", ok, err)
	}
	sqlDB, err := db.DB()
	if err != nil {
		t.Fatal(err)
	}
	if err := sqlDB.Close(); err != nil {
		t.Fatal(err)
	}
	if ok, err := dao.AccessibleE(t.Context(), db, "private", "owner"); ok || err == nil {
		t.Fatalf("closed database: %v %v", ok, err)
	}
	if dao.Accessible(t.Context(), db, "private", "owner") {
		t.Fatal("Accessible grants on a database error")
	}
}

// GetKBByIDAndUserID and GetKBByNameAndUserID answer as the fork's get_kb_by_id and
// get_kb_by_name: the dataset, only when Accessible grants it.
func TestKnowledgebaseDAO_GetKBByUserFollowsAccessible(t *testing.T) {
	db := setupKBTestDB(t)
	dao := NewKnowledgebaseDAO()
	ctx := t.Context()

	createKBAccessFixture(t, db, "private", string(entity.TenantPermissionMe), string(entity.StatusValid))
	createKBAccessFixture(t, db, "team", string(entity.TenantPermissionTeam), string(entity.StatusValid))
	createKBAccessFixture(t, db, "deleted", string(entity.TenantPermissionTeam), string(entity.StatusInvalid))
	createTenant(t, db, "owner", string(entity.StatusValid))
	createUserTenant(t, db, "member", "owner", string(entity.StatusValid))
	createUserTenantWithRole(t, db, "invited", "owner", "invite", string(entity.StatusValid))

	tests := []struct {
		name, kbID, userID string
		want               bool
	}{
		{"owner private", "private", "owner", true},
		{"member private", "private", "member", false},
		{"member team", "team", "member", true},
		{"invited team", "team", "invited", false},
		{"owner deleted", "deleted", "owner", false},
		{"unrelated team", "team", "other", false},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			byID, err := dao.GetKBByIDAndUserID(ctx, db, tt.kbID, tt.userID)
			if err != nil {
				t.Fatal(err)
			}
			byName, err := dao.GetKBByNameAndUserID(ctx, db, tt.kbID, tt.userID)
			if err != nil {
				t.Fatal(err)
			}
			if got := len(byID) == 1 && byID[0].ID == tt.kbID; got != tt.want {
				t.Fatalf("GetKBByIDAndUserID(%q, %q) found=%v, want %v", tt.kbID, tt.userID, got, tt.want)
			}
			if got := len(byName) == 1 && byName[0].ID == tt.kbID; got != tt.want {
				t.Fatalf("GetKBByNameAndUserID(%q, %q) found=%v, want %v", tt.kbID, tt.userID, got, tt.want)
			}
		})
	}
}

// Two valid datasets share a name; only the second is accessible: the lookup must not
// stop at the first row.
func TestKnowledgebaseDAO_GetKBByNameSkipsInaccessibleDuplicates(t *testing.T) {
	db := setupKBTestDB(t)
	dao := NewKnowledgebaseDAO()
	for _, kb := range []entity.Knowledgebase{
		{ID: "a-private", TenantID: "owner", CreatedBy: "owner", Name: "shared", EmbdID: "e", Permission: string(entity.TenantPermissionMe), Status: stringPtr(string(entity.StatusValid))},
		{ID: "b-team", TenantID: "owner", CreatedBy: "owner", Name: "shared", EmbdID: "e", Permission: string(entity.TenantPermissionTeam), Status: stringPtr(string(entity.StatusValid))},
	} {
		if err := db.Create(&kb).Error; err != nil {
			t.Fatal(err)
		}
	}
	createTenant(t, db, "owner", string(entity.StatusValid))
	createUserTenant(t, db, "member", "owner", string(entity.StatusValid))

	got, err := dao.GetKBByNameAndUserID(t.Context(), db, "shared", "member")
	if err != nil {
		t.Fatal(err)
	}
	if len(got) != 1 || got[0].ID != "b-team" {
		t.Fatalf("GetKBByNameAndUserID = %+v, want b-team", got)
	}
}

func TestUserTenantDAO_IsJoinedTenant(t *testing.T) {
	db := setupKBTestDB(t)
	createTenant(t, db, "on", string(entity.StatusValid))
	createTenant(t, db, "off", string(entity.StatusInvalid))
	createUserTenant(t, db, "member", "on", string(entity.StatusValid))
	createUserTenant(t, db, "revoked", "on", string(entity.StatusInvalid))
	createUserTenantWithRole(t, db, "invited", "on", "invite", string(entity.StatusValid))
	createUserTenant(t, db, "member", "off", string(entity.StatusValid))
	createUserTenant(t, db, "member", "no-tenant-row", string(entity.StatusValid))

	for _, tc := range []struct {
		user, tenant string
		want         bool
	}{
		{"member", "on", true},
		{"revoked", "on", false},
		{"invited", "on", false},
		{"member", "off", false},
		{"member", "no-tenant-row", false},
		{"stranger", "on", false},
	} {
		got, err := NewUserTenantDAO().IsJoinedTenant(t.Context(), db, tc.user, tc.tenant)
		if err != nil {
			t.Fatal(err)
		}
		if got != tc.want {
			t.Fatalf("IsJoinedTenant(%q, %q) = %v, want %v", tc.user, tc.tenant, got, tc.want)
		}
	}
}

func TestUserTenantDAO_GetJoinedTenantIDsByUserID(t *testing.T) {
	db := setupKBTestDB(t)
	createTenant(t, db, "on", string(entity.StatusValid))
	createTenant(t, db, "off", string(entity.StatusInvalid))
	createTenant(t, db, "pending", string(entity.StatusValid))
	createUserTenant(t, db, "user", "on", string(entity.StatusValid))
	createUserTenant(t, db, "user", "off", string(entity.StatusValid))
	createUserTenantWithRole(t, db, "user", "pending", "invite", string(entity.StatusValid))
	createUserTenantWithRole(t, db, "user", "user", "owner", string(entity.StatusValid))

	got, err := NewUserTenantDAO().GetJoinedTenantIDsByUserID(t.Context(), db, "user")
	if err != nil {
		t.Fatal(err)
	}
	if len(got) != 1 || got[0] != "on" {
		t.Fatalf("GetJoinedTenantIDsByUserID = %v, want [on]", got)
	}
}

// A database fault is an error, not a denial (the lookups and the update lock report it).
func TestKnowledgebaseDAO_LookupsReportDatabaseErrors(t *testing.T) {
	db := setupKBTestDB(t)
	dao := NewKnowledgebaseDAO()
	createKBAccessFixture(t, db, "team", string(entity.TenantPermissionTeam), string(entity.StatusValid))
	if err := db.Migrator().DropTable(&entity.Tenant{}); err != nil {
		t.Fatal(err)
	}
	if _, err := dao.GetKBByIDAndUserID(t.Context(), db, "team", "member"); err == nil {
		t.Fatal("GetKBByIDAndUserID hid a database error as a denial")
	}
	if _, err := dao.GetKBByNameAndUserID(t.Context(), db, "team", "member"); err == nil {
		t.Fatal("GetKBByNameAndUserID hid a database error as a denial")
	}
	if dao.Accessible(t.Context(), db, "team", "member") {
		t.Fatal("Accessible must fail closed on a database error")
	}
}

func TestKnowledgebaseDAO_DecreaseDocumentNum(t *testing.T) {
	db := setupKBTestDB(t)
	pushDB(t, db)
	dao := NewKnowledgebaseDAO()

	testKnowledgebase(t, db, "kb-1", 5, 100, 50)

	ctx := t.Context()
	err := dao.DecreaseDocumentNum(ctx, db, "kb-1", 1, 20, 10)
	if err != nil {
		t.Fatalf("DecreaseDocumentNum failed: %v", err)
	}

	kb, err := dao.GetByID(ctx, db, "kb-1")
	if err != nil {
		t.Fatalf("GetByID failed: %v", err)
	}
	if kb.DocNum != 4 {
		t.Fatalf("doc_num: expected 4, got %d", kb.DocNum)
	}
	if kb.TokenNum != 90 {
		t.Fatalf("token_num: expected 90, got %d", kb.TokenNum)
	}
	if kb.ChunkNum != 30 {
		t.Fatalf("chunk_num: expected 30, got %d", kb.ChunkNum)
	}
}

func TestKnowledgebaseDAO_DecreaseDocumentNum_ZeroDecrement(t *testing.T) {
	db := setupKBTestDB(t)
	pushDB(t, db)
	dao := NewKnowledgebaseDAO()

	ctx := t.Context()

	testKnowledgebase(t, db, "kb-2", 3, 60, 15)

	err := dao.DecreaseDocumentNum(ctx, db, "kb-2", 0, 0, 0)
	if err != nil {
		t.Fatalf("DecreaseDocumentNum failed: %v", err)
	}

	kb, err := dao.GetByID(ctx, db, "kb-2")
	if err != nil {
		t.Fatalf("GetByID failed: %v", err)
	}
	if kb.DocNum != 3 {
		t.Fatalf("doc_num should be unchanged: expected 3, got %d", kb.DocNum)
	}
	if kb.TokenNum != 60 {
		t.Fatalf("token_num should be unchanged: expected 60, got %d", kb.TokenNum)
	}
	if kb.ChunkNum != 15 {
		t.Fatalf("chunk_num should be unchanged: expected 15, got %d", kb.ChunkNum)
	}
}

// knowledgebaseQualifiedOrderExpressions are clause fragments rather than
// column names. GetByTenantIDs prefixes the value with "knowledgebase.", so
// these stand in for the `orderby` query parameter that reaches it from the
// dataset list request (issue #14268).
var knowledgebaseQualifiedOrderExpressions = []string{
	"name, (SELECT inner_kb.id FROM knowledgebase AS inner_kb WHERE inner_kb.id = knowledgebase.id)",
}

// knowledgebaseOrderExpressions are the unprefixed counterparts used by
// GetList.
var knowledgebaseOrderExpressions = []string{
	"(SELECT inner_kb.name FROM knowledgebase AS inner_kb WHERE inner_kb.id = knowledgebase.id)",
}

// seedOrderableKnowledgebases creates three datasets whose create_time order is
// the reverse of their name order, so a test can tell which column the ORDER BY
// clause actually used.
func seedOrderableKnowledgebases(t *testing.T, db *gorm.DB) {
	t.Helper()
	kbs := []entity.Knowledgebase{
		{ID: "kb-1", TenantID: "t1", Name: "zulu", EmbdID: "embd-1", CreatedBy: "t1", Permission: "me", Status: stringPtr(string(entity.StatusValid)), BaseModel: entity.BaseModel{CreateTime: int64Ptr(100)}},
		{ID: "kb-2", TenantID: "t1", Name: "mike", EmbdID: "embd-1", CreatedBy: "t1", Permission: "me", Status: stringPtr(string(entity.StatusValid)), BaseModel: entity.BaseModel{CreateTime: int64Ptr(200)}},
		{ID: "kb-3", TenantID: "t1", Name: "alpha", EmbdID: "embd-1", CreatedBy: "t1", Permission: "me", Status: stringPtr(string(entity.StatusValid)), BaseModel: entity.BaseModel{CreateTime: int64Ptr(300)}},
	}
	for i := range kbs {
		if err := db.Create(&kbs[i]).Error; err != nil {
			t.Fatalf("failed to create knowledgebase %s: %v", kbs[i].ID, err)
		}
	}
}

func assertKnowledgebaseIDOrder(t *testing.T, got, want []string, orderby string) {
	t.Helper()
	if len(got) != len(want) {
		t.Fatalf("orderby %q returned %d rows, want %d", orderby, len(got), len(want))
	}
	for i := range got {
		if got[i] != want[i] {
			t.Fatalf("orderby %q produced order %v, want %v: the expression reached the ORDER BY clause", orderby, got, want)
		}
	}
}

// TestKnowledgebaseDAOGetByTenantIDsOrderByExpressionFallsBack checks that an
// `orderby` value that is not an allowed column name leaves the rows in the
// default create_time order.
func TestKnowledgebaseDAOGetByTenantIDsOrderByExpressionFallsBack(t *testing.T) {
	db := setupKBTestDB(t)
	if err := db.AutoMigrate(&entity.User{}); err != nil {
		t.Fatalf("failed to migrate user: %v", err)
	}
	pushDB(t, db)
	seedOrderableKnowledgebases(t, db)
	ctx := t.Context()
	d := NewKnowledgebaseDAO()

	for _, orderby := range knowledgebaseQualifiedOrderExpressions {
		t.Run(orderby, func(t *testing.T) {
			rows, _, err := d.GetByTenantIDs(ctx, db, []string{"t1"}, "t1", 1, 10, []OrderTerm{{Column: orderby}}, "", "", "", "", nil)
			if err != nil {
				t.Fatalf("GetByTenantIDs with orderby %q: %v", orderby, err)
			}
			ids := make([]string, 0, len(rows))
			for _, row := range rows {
				ids = append(ids, row.ID)
			}
			assertKnowledgebaseIDOrder(t, ids, []string{"kb-1", "kb-2", "kb-3"}, orderby)
		})
	}
}

// TestKnowledgebaseDAOGetListOrderByExpressionFallsBack is the GetList
// counterpart, which builds the clause without the table prefix.
func TestKnowledgebaseDAOGetListOrderByExpressionFallsBack(t *testing.T) {
	db := setupKBTestDB(t)
	pushDB(t, db)
	seedOrderableKnowledgebases(t, db)
	ctx := t.Context()
	d := NewKnowledgebaseDAO()

	for _, orderby := range knowledgebaseOrderExpressions {
		t.Run(orderby, func(t *testing.T) {
			rows, _, err := d.GetList(ctx, db, []string{"t1"}, "t1", 1, 10, []OrderTerm{{Column: orderby}}, "", "")
			if err != nil {
				t.Fatalf("GetList with orderby %q: %v", orderby, err)
			}
			ids := make([]string, 0, len(rows))
			for _, row := range rows {
				ids = append(ids, row.ID)
			}
			assertKnowledgebaseIDOrder(t, ids, []string{"kb-1", "kb-2", "kb-3"}, orderby)
		})
	}
}

// TestKnowledgebaseDAOOrderByAllowedColumn checks that the allowlist still
// honors a real column in both directions on both list paths.
func TestKnowledgebaseDAOOrderByAllowedColumn(t *testing.T) {
	db := setupKBTestDB(t)
	if err := db.AutoMigrate(&entity.User{}); err != nil {
		t.Fatalf("failed to migrate user: %v", err)
	}
	pushDB(t, db)
	seedOrderableKnowledgebases(t, db)
	ctx := t.Context()
	d := NewKnowledgebaseDAO()

	rows, _, err := d.GetByTenantIDs(ctx, db, []string{"t1"}, "t1", 1, 10, []OrderTerm{{Column: "name"}}, "", "", "", "", nil)
	if err != nil {
		t.Fatalf("GetByTenantIDs ascending by name: %v", err)
	}
	ids := make([]string, 0, len(rows))
	for _, row := range rows {
		ids = append(ids, row.ID)
	}
	assertKnowledgebaseIDOrder(t, ids, []string{"kb-3", "kb-2", "kb-1"}, "name")

	listed, _, err := d.GetList(ctx, db, []string{"t1"}, "t1", 1, 10, []OrderTerm{{Column: "name", Desc: true}}, "", "")
	if err != nil {
		t.Fatalf("GetList descending by name: %v", err)
	}
	listedIDs := make([]string, 0, len(listed))
	for _, row := range listed {
		listedIDs = append(listedIDs, row.ID)
	}
	assertKnowledgebaseIDOrder(t, listedIDs, []string{"kb-1", "kb-2", "kb-3"}, "name")
}
