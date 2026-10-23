package service

import (
	"errors"
	"testing"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/permission"
)

func setupChatChannelServiceTestDB(t *testing.T) *gorm.DB {
	t.Helper()

	db, err := gorm.Open(sqlite.Open(":memory:"), &gorm.Config{
		TranslateError: true,
	})
	if err != nil {
		t.Fatalf("failed to open sqlite: %v", err)
	}

	if err = db.AutoMigrate(&entity.ChatChannel{}, &entity.Chat{}, &entity.UserTenant{}, &entity.Tenant{}); err != nil {
		t.Fatalf("failed to migrate test schema: %v", err)
	}

	origDB := dao.DB
	dao.DB = db
	t.Cleanup(func() {
		dao.DB = origDB
	})

	return db
}

func createServiceTestDialog(t *testing.T, db *gorm.DB, id, tenantID, name string) *entity.Chat {
	t.Helper()

	dialogName := name
	status := string(entity.StatusValid)
	dialog := &entity.Chat{
		ID:           id,
		TenantID:     tenantID,
		Name:         &dialogName,
		LLMID:        "model-a",
		LLMSetting:   entity.JSONMap{"temperature": 0.1},
		PromptType:   "simple",
		PromptConfig: entity.JSONMap{"system": "sys"},
		KBIDs:        entity.JSONSlice{"kb-1"},
		Status:       &status,
	}
	if err := db.Create(dialog).Error; err != nil {
		t.Fatalf("failed to create dialog: %v", err)
	}
	return dialog
}

func createServiceTestChannel(t *testing.T, db *gorm.DB, channel *entity.ChatChannel) *entity.ChatChannel {
	t.Helper()

	if err := db.Create(channel).Error; err != nil {
		t.Fatalf("failed to create chat channel: %v", err)
	}
	return channel
}

func createServiceTestMembership(t *testing.T, db *gorm.DB, userID, tenantID string) {
	t.Helper()
	createServiceTestMembershipWith(t, db, userID, tenantID, "normal", "1")
}

// createServiceTestMembershipWith creates the tenant row (if absent, with tenantStatus)
// and a valid membership with the given role.
func createServiceTestMembershipWith(t *testing.T, db *gorm.DB, userID, tenantID, role, tenantStatus string) {
	t.Helper()

	if err := db.Where("id = ?", tenantID).FirstOrCreate(&entity.Tenant{ID: tenantID, Status: &tenantStatus}).Error; err != nil {
		t.Fatalf("failed to create tenant: %v", err)
	}
	status := "1"
	member := &entity.UserTenant{
		ID:       userID + "_" + tenantID,
		UserID:   userID,
		TenantID: tenantID,
		Role:     role,
		Status:   &status,
	}
	if err := db.Create(member).Error; err != nil {
		t.Fatalf("failed to create tenant membership: %v", err)
	}
}

func TestChatChannelServiceCreateAndList(t *testing.T) {
	db := setupChatChannelServiceTestDB(t)
	createServiceTestDialog(t, db, "dialog-1", "tenant-1", "Assistant A")

	svc := NewChatChannelService()
	chatID := "dialog-1"

	ctx := t.Context()
	channel, err := svc.CreateChatChannel(
		ctx,
		"tenant-1",
		"bot-a",
		"dingtalk",
		entity.JSONMap{"token": "abc"},
		&chatID,
	)
	if err != nil {
		t.Fatalf("CreateChatChannel failed: %v", err)
	}
	if channel.ID == "" {
		t.Fatal("expected generated id")
	}
	if channel.TenantID != "tenant-1" || channel.Name != "bot-a" || channel.Channel != "dingtalk" {
		t.Fatalf("unexpected created channel: %+v", channel)
	}

	list, err := svc.List(ctx, "tenant-1")
	if err != nil {
		t.Fatalf("List failed: %v", err)
	}
	if len(list) != 1 {
		t.Fatalf("expected 1 channel, got %d", len(list))
	}
	if list[0].DialogName == nil || *list[0].DialogName != "Assistant A" {
		t.Fatalf("expected joined dialog name, got %+v", list[0])
	}
}

func TestChatChannelServiceGetChatChannelAllowsJoinedTenant(t *testing.T) {
	db := setupChatChannelServiceTestDB(t)
	createServiceTestChannel(t, db, &entity.ChatChannel{
		ID:       "cc-1",
		TenantID: "tenant-1",
		Name:     "bot-a",
		Channel:  "wecom",
		Config:   entity.JSONMap{"token": "abc"},
		Status:   1,
	})
	createServiceTestMembership(t, db, "user-2", "tenant-1")

	ctx := t.Context()
	channel, code, err := NewChatChannelService().GetChatChannel(ctx, "user-2", "cc-1")
	if err != nil {
		t.Fatalf("GetChatChannel failed: %v", err)
	}
	if code != common.CodeSuccess {
		t.Fatalf("expected success code, got %v", code)
	}
	if channel == nil || channel.ID != "cc-1" {
		t.Fatalf("unexpected channel: %+v", channel)
	}
}

// An invitation not yet accepted and a disabled tenant grant nothing (the fork's
// get_joined_tenants_by_user_id; L29).
func TestChatChannelServiceGetChatChannelRejectsNonJoinedMembers(t *testing.T) {
	db := setupChatChannelServiceTestDB(t)
	for _, tc := range []struct{ tenant, user, role, tenantStatus string }{
		{"tenant-1", "invited", "invite", "1"},
		{"tenant-off", "member", "normal", "0"},
	} {
		createServiceTestChannel(t, db, &entity.ChatChannel{ID: "cc-" + tc.user, TenantID: tc.tenant, Name: "bot-" + tc.user,
			Channel: "wecom", Config: entity.JSONMap{"token": "abc"}, Status: 1})
		createServiceTestMembershipWith(t, db, tc.user, tc.tenant, tc.role, tc.tenantStatus)
		_, code, err := NewChatChannelService().GetChatChannel(t.Context(), tc.user, "cc-"+tc.user)
		if code != common.CodeAuthenticationError {
			t.Fatalf("%s: expected an authentication denial, got code %v err %v", tc.user, code, err)
		}
	}
}

func TestChatChannelServiceListUsesPermissionScope(t *testing.T) {
	db := setupChatChannelServiceTestDB(t)
	createServiceTestChannel(t, db, &entity.ChatChannel{
		ID: "channel-team", TenantID: "tenant-1", Name: "team", Channel: "wecom", Config: entity.JSONMap{}, Status: 1,
	})
	createServiceTestChannel(t, db, &entity.ChatChannel{
		ID: "channel-other", TenantID: "tenant-2", Name: "other", Channel: "wecom", Config: entity.JSONMap{}, Status: 1,
	})
	createServiceTestMembership(t, db, "user-2", "tenant-1")

	channels, err := NewChatChannelService().List(t.Context(), "user-2")
	if err != nil {
		t.Fatalf("List() failed: %v", err)
	}
	if len(channels) != 1 || channels[0].ID != "channel-team" {
		t.Fatalf("List() = %+v, want only member-visible channel-team", channels)
	}
}

func TestChatChannelServiceUpdateChatChannelSuccess(t *testing.T) {
	db := setupChatChannelServiceTestDB(t)
	createServiceTestDialog(t, db, "dialog-1", "tenant-1", "Assistant A")
	createServiceTestDialog(t, db, "dialog-2", "tenant-1", "Assistant B")
	chatID := "dialog-1"
	createServiceTestChannel(t, db, &entity.ChatChannel{
		ID:       "cc-1",
		TenantID: "tenant-1",
		Name:     "bot-a",
		Channel:  "wecom",
		Config:   entity.JSONMap{"token": "old"},
		ChatID:   &chatID,
		Status:   1,
	})

	ctx := t.Context()
	updated, code, err := NewChatChannelService().UpdateChatChannel(ctx, "tenant-1", "cc-1", map[string]interface{}{
		"name":    "bot-b",
		"config":  map[string]interface{}{"token": "new"},
		"chat_id": "dialog-2",
	})
	if err != nil {
		t.Fatalf("UpdateChatChannel failed: %v", err)
	}
	if code != common.CodeSuccess {
		t.Fatalf("expected success code, got %v", code)
	}
	if updated.Name != "bot-b" {
		t.Fatalf("expected updated name, got %+v", updated)
	}
	if updated.ChatID == nil || *updated.ChatID != "dialog-2" {
		t.Fatalf("expected updated chat_id, got %+v", updated.ChatID)
	}
	if updated.Config["token"] != "new" {
		t.Fatalf("expected updated config, got %+v", updated.Config)
	}
}

func TestChatChannelServiceUpdateChatChannelRejectsCrossTenantDialog(t *testing.T) {
	db := setupChatChannelServiceTestDB(t)
	createServiceTestDialog(t, db, "dialog-2", "tenant-2", "Assistant B")
	createServiceTestChannel(t, db, &entity.ChatChannel{
		ID:       "cc-1",
		TenantID: "tenant-1",
		Name:     "bot-a",
		Channel:  "wecom",
		Config:   entity.JSONMap{"token": "old"},
		Status:   1,
	})

	ctx := t.Context()
	_, code, err := NewChatChannelService().UpdateChatChannel(ctx, "tenant-1", "cc-1", map[string]interface{}{
		"chat_id": "dialog-2",
	})
	if code != common.CodeNotFound {
		t.Fatalf("expected hidden not-found error, got %v", code)
	}
	if !errors.Is(err, permission.ErrPermissionDenied) {
		t.Fatalf("expected permission denial, got %v", err)
	}
}

func TestChatChannelServiceUpdateChatChannelRequiresChannelOwnerAccess(t *testing.T) {
	db := setupChatChannelServiceTestDB(t)
	createServiceTestDialog(t, db, "dialog-2", "tenant-2", "Assistant B")
	createServiceTestChannel(t, db, &entity.ChatChannel{
		ID:       "cc-1",
		TenantID: "tenant-1",
		Name:     "bot-a",
		Channel:  "wecom",
		Config:   entity.JSONMap{"token": "old"},
		Status:   1,
	})
	createServiceTestMembership(t, db, "user-1", "tenant-1")
	createServiceTestMembership(t, db, "user-1", "tenant-2")

	_, code, err := NewChatChannelService().UpdateChatChannel(t.Context(), "user-1", "cc-1", map[string]interface{}{
		"chat_id": "dialog-2",
	})
	if code != common.CodeNotFound || !errors.Is(err, permission.ErrPermissionDenied) {
		t.Fatalf("UpdateChatChannel() = (%d, %v), want hidden denial because channel owner cannot use Chat", code, err)
	}
}

func TestChatChannelServiceDeleteChatChannel(t *testing.T) {
	db := setupChatChannelServiceTestDB(t)
	createServiceTestChannel(t, db, &entity.ChatChannel{
		ID:       "cc-1",
		TenantID: "tenant-1",
		Name:     "bot-a",
		Channel:  "wecom",
		Config:   entity.JSONMap{"token": "old"},
		Status:   1,
	})

	svc := NewChatChannelService()

	ctx := t.Context()
	deleted, code, err := svc.DeleteChatChannel(ctx, "user-2", "cc-1")
	if code != common.CodeNotFound || !errors.Is(err, permission.ErrPermissionDenied) {
		t.Fatalf("expected hidden permission denial, got code=%v err=%v", code, err)
	}
	if err == nil {
		t.Fatal("expected authorization error")
	}
	if deleted {
		t.Fatal("expected delete to be rejected")
	}

	deleted, code, err = svc.DeleteChatChannel(ctx, "tenant-1", "cc-1")
	if err != nil {
		t.Fatalf("DeleteChatChannel failed: %v", err)
	}
	if code != common.CodeSuccess || !deleted {
		t.Fatalf("unexpected delete result: deleted=%v code=%v err=%v", deleted, code, err)
	}

	if _, err = dao.NewChatChannel().GetByID(ctx, dao.DB, "cc-1"); err == nil {
		t.Fatal("expected deleted record to be gone")
	}
}

// Connector access admits tenant members as the fork's connector service does
// (get_joined_tenants_by_user_id; L29): owner, joined member; not an invitation or a
// member of a disabled tenant.
func TestConnectorServiceCanAccessConnectorFollowsJoinRule(t *testing.T) {
	db := setupChatChannelServiceTestDB(t)
	createServiceTestMembershipWith(t, db, "member", "tenant-1", "normal", "1")
	createServiceTestMembershipWith(t, db, "invited", "tenant-1", "invite", "1")
	createServiceTestMembershipWith(t, db, "member", "tenant-off", "normal", "0")

	for _, tc := range []struct {
		user, tenant string
		want         bool
	}{
		{"tenant-1", "tenant-1", true},
		{"member", "tenant-1", true},
		{"invited", "tenant-1", false},
		{"member", "tenant-off", false},
		{"stranger", "tenant-1", false},
	} {
		connectorID := "c-" + tc.tenant
		if err := db.Where("id = ?", connectorID).FirstOrCreate(&entity.Connector{ID: connectorID, TenantID: tc.tenant, Name: connectorID,
			Source: "s3", InputType: "poll", Config: entity.JSONMap{}}).Error; err != nil {
			t.Fatal(err)
		}
		err := permission.NewDatabaseChecker(db).CheckResource(t.Context(), permission.Subject{UserID: tc.user},
			permission.ResourceRef{Kind: permission.ResourceKindConnector, ID: connectorID}, permission.OperationRead)
		if got := err == nil; got != tc.want {
			t.Fatalf("connector access (%q on %q) = %v, want %v", tc.user, tc.tenant, err, tc.want)
		}
	}
}
