//go:build !ee

package service

import (
	"os"
	"path/filepath"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/testutil"
	"ragflow/internal/server"
)

// RC-798: a deactivated user's API keys, beta keys, sessions and logins are
// refused. The inactive owner keeps a non-empty access_token, as a real
// deactivation leaves it, so only the is_active check can refuse.

const (
	rc798APIKey  = "rc798-api-key"
	rc798BetaKey = "rc798-beta-key"
)

// seedRC798APITokenOwner creates one tenant, its owner with the given
// is_active, and one API token carrying a beta key.
func seedRC798APITokenOwner(t *testing.T, isActive string) {
	t.Helper()
	setupUserBetaServiceDB(t)
	status := "1"
	userID := "rc798-user"
	beta := rc798BetaKey
	for _, row := range []any{
		&entity.Tenant{ID: "rc798-tenant", Status: &status},
		&entity.User{ID: userID, Email: "rc798@example.com", Nickname: "RC798", AccessToken: new("rc798-live-access-token"),
			IsAuthenticated: "1", IsActive: isActive, IsAnonymous: "0", Status: &status},
		&entity.UserTenant{ID: "rc798-membership", UserID: userID, TenantID: "rc798-tenant", Role: "owner", Status: &status},
		&entity.APIToken{TenantID: "rc798-tenant", UserID: &userID, Token: rc798APIKey, Beta: &beta},
	} {
		if err := dao.DB.Create(row).Error; err != nil {
			t.Fatalf("seed %T: %v", row, err)
		}
	}
	var stored entity.User
	if err := dao.DB.Take(&stored, "id = ?", userID).Error; err != nil || stored.IsActive != isActive {
		t.Fatalf("seeded is_active = %q (%v), want %q", stored.IsActive, err, isActive)
	}
}

func wantRC798Refused(t *testing.T, identity *AuthIdentity, code common.ErrorCode, err error) {
	t.Helper()
	if err == nil || code != common.CodeUnauthorized || identity != nil {
		t.Fatalf("inactive owner resolved: identity=%v code=%v err=%v; want CodeUnauthorized and no identity", identityUserID(identity), code, err)
	}
}

func wantRC798Resolved(t *testing.T, identity *AuthIdentity, code common.ErrorCode, err error) {
	t.Helper()
	if err != nil || code != common.CodeSuccess || identityUserID(identity) != "rc798-user" {
		t.Fatalf("active owner: identity=%v code=%v err=%v; want rc798-user", identityUserID(identity), code, err)
	}
}

func TestRC798P1_APIKeyOfInactiveOwnerRefused(t *testing.T) {
	seedRC798APITokenOwner(t, "0")
	identity, code, err := NewUserService().ResolveAPIToken(t.Context(), "Bearer "+rc798APIKey)
	wantRC798Refused(t, identity, code, err)
}

func TestRC798C1_APIKeyOfActiveOwnerResolves(t *testing.T) {
	seedRC798APITokenOwner(t, "1")
	identity, code, err := NewUserService().ResolveAPIToken(t.Context(), "Bearer "+rc798APIKey)
	wantRC798Resolved(t, identity, code, err)
}

func TestRC798P2_BetaKeyOfInactiveOwnerRefused(t *testing.T) {
	seedRC798APITokenOwner(t, "0")
	identity, code, err := NewUserService().ResolveBetaAPIToken(t.Context(), "Bearer "+rc798BetaKey)
	wantRC798Refused(t, identity, code, err)
}

func TestRC798C2_BetaKeyOfActiveOwnerResolves(t *testing.T) {
	seedRC798APITokenOwner(t, "1")
	identity, code, err := NewUserService().ResolveBetaAPIToken(t.Context(), "Bearer "+rc798BetaKey)
	wantRC798Resolved(t, identity, code, err)
}

// seedRC798ChannelKeys builds a tenant "owner" with a member, an agent shared
// with the team (both may run it) bound to a channel, and one API key per
// user. It returns the channel and the keys in GetByTenantID's order.
func seedRC798ChannelKeys(t *testing.T) (*entity.ChatChannel, []*entity.APIToken) {
	t.Helper()
	db := setupChatChannelServiceTestDB(t)
	if err := db.AutoMigrate(&entity.APIToken{}); err != nil {
		t.Fatal(err)
	}
	serviceTestContext(t, "owner", "owner", "member")
	for _, row := range []any{
		&entity.User{ID: "owner", Email: "owner@example.com", AccessToken: new("owner-access")},
		&entity.User{ID: "member", Email: "member@example.com", AccessToken: new("member-access")},
		&entity.APIToken{TenantID: "owner", UserID: new("owner"), Token: "owner-key"},
		&entity.APIToken{TenantID: "owner", UserID: new("member"), Token: "member-key"},
		&entity.UserCanvas{ID: "target", UserID: "owner", Permission: string(entity.TenantPermissionTeam)},
	} {
		if err := db.Create(row).Error; err != nil {
			t.Fatal(err)
		}
	}
	channel := createServiceTestChannel(t, db, &entity.ChatChannel{Config: entity.JSONMap{}, ID: "channel", TenantID: "owner",
		Name: "Support", Status: 1, AgentID: new("target")})
	keys, err := dao.NewAPITokenDAO().GetByTenantID(t.Context(), db, "owner")
	if err != nil || len(keys) != 2 {
		t.Fatalf("GetByTenantID = %d keys, %v; want 2", len(keys), err)
	}
	return channel, keys
}

// C3: with both owners active, the first key GetByTenantID returns is chosen;
// P3 inactivates exactly that key's owner.
func TestRC798C3_BothOwnersActiveFirstKeyChosen(t *testing.T) {
	channel, keys := seedRC798ChannelKeys(t)
	t.Logf("GetByTenantID order: %s (user %s), %s (user %s)", keys[0].Token, *keys[0].UserID, keys[1].Token, *keys[1].UserID)
	got, err := chatChannelExecutionKey(t.Context(), channel)
	if err != nil || got != keys[0].Token {
		t.Fatalf("chatChannelExecutionKey = %q, %v; want the first key %q", got, err, keys[0].Token)
	}
}

func TestRC798P3_InactiveFirstOwnerFallsThroughToSecondKey(t *testing.T) {
	channel, keys := seedRC798ChannelKeys(t)
	if err := dao.DB.Model(&entity.User{}).Where("id = ?", *keys[0].UserID).Update("is_active", "0").Error; err != nil {
		t.Fatal(err)
	}
	got, err := chatChannelExecutionKey(t.Context(), channel)
	if err != nil || got != keys[1].Token {
		t.Fatalf("chatChannelExecutionKey = %q, %v; want the second key %q (first owner %s inactive)", got, err, keys[1].Token, *keys[0].UserID)
	}
}

// seedRC798LoginRow stores a user row with the given is_active and returns the
// struct as the login read it before the row changed: active, same password.
func seedRC798LoginRow(t *testing.T, rowActive string) *entity.User {
	t.Helper()
	db := testutil.SetupTestDB(t, &entity.User{})
	t.Cleanup(testutil.ReplaceDBForTest(t, db))
	if err := db.Create(&entity.User{ID: "user-id", Email: "login@example.com", Password: new("hash"),
		AccessToken: new("old-token"), IsActive: rowActive}).Error; err != nil {
		t.Fatal(err)
	}
	return &entity.User{ID: "user-id", Email: "login@example.com", Password: new("hash"), AccessToken: new("old-token"), IsActive: "1"}
}

func rc798StoredToken(t *testing.T, id string) string {
	t.Helper()
	var saved entity.User
	if err := dao.DB.Take(&saved, "id = ?", id).Error; err != nil {
		t.Fatal(err)
	}
	if saved.AccessToken == nil {
		return ""
	}
	return *saved.AccessToken
}

func TestRC798P5_LoginAfterDeactivationRefused(t *testing.T) {
	read := seedRC798LoginRow(t, "0")
	user, code, err := completePasswordLogin(t.Context(), read)
	if err == nil || code != common.CodeAuthenticationError || user != nil {
		t.Fatalf("login of a deactivated row: user=%v code=%v err=%v; want CodeAuthenticationError", user != nil, code, err)
	}
	if got := rc798StoredToken(t, "user-id"); got != "old-token" {
		t.Fatalf("refused login wrote access_token %q", got)
	}
}

func TestRC798C5_LoginOfActiveRowWritesToken(t *testing.T) {
	read := seedRC798LoginRow(t, "1")
	user, code, err := completePasswordLogin(t.Context(), read)
	if err != nil || code != common.CodeSuccess || user == nil {
		t.Fatalf("login of an active row: code=%v err=%v", code, err)
	}
	if got := rc798StoredToken(t, "user-id"); got == "old-token" || got != *user.AccessToken {
		t.Fatalf("stored access_token %q, want the new token %q", got, *user.AccessToken)
	}
}

const rc798Secret = "rc798-test-secret"

// seedRC798SessionUser stores a user whose access_token is live and returns a
// signed session token for it. The secret comes from RAGFLOW_SECRET_KEY
// through a fresh server configuration, restored after the test.
func seedRC798SessionUser(t *testing.T, isActive string) string {
	t.Helper()
	db := testutil.SetupTestDB(t, &entity.User{})
	t.Cleanup(testutil.ReplaceDBForTest(t, db))
	t.Setenv(common.EnvRAGFlowSecretKey, rc798Secret)
	conf := filepath.Join(t.TempDir(), "service_conf.yaml")
	if err := os.WriteFile(conf, []byte("general: {}\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(server.SaveConfig())
	if err := server.Init(conf); err != nil {
		t.Fatalf("server.Init: %v", err)
	}
	access := "rc798-session-access-token-0123456789"
	status := "1"
	if err := db.Create(&entity.User{ID: "rc798-user", Email: "session@example.com", AccessToken: &access,
		IsActive: isActive, Status: &status}).Error; err != nil {
		t.Fatal(err)
	}
	token, err := common.DumpAccessToken(access, "", rc798Secret)
	if err != nil {
		t.Fatal(err)
	}
	return "Bearer " + token
}

func TestRC798P9_SessionOfInactiveRowRefused(t *testing.T) {
	authorization := seedRC798SessionUser(t, "0")
	identity, code, err := NewUserService().ResolveAccessToken(t.Context(), authorization)
	wantRC798Refused(t, identity, code, err)
}

func TestRC798C9_SessionOfActiveRowResolves(t *testing.T) {
	authorization := seedRC798SessionUser(t, "1")
	identity, code, err := NewUserService().ResolveAccessToken(t.Context(), authorization)
	wantRC798Resolved(t, identity, code, err)
}
