//go:build !ee

package admin

import (
	"strings"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/testutil"
)

// RC-813 (reopens RC-798): the admin user writers write only their own
// columns. userWriteHook changes the row between each writer's read and its
// write, as a concurrent admin action would.

const rc798Email = "rc798@example.com"

func seedRC798AdminUser(t *testing.T, superuser bool) {
	t.Helper()
	db := testutil.SetupTestDB(t, &entity.User{})
	t.Cleanup(testutil.ReplaceDBForTest(t, db))
	status := string(entity.StatusValid)
	if err := db.Create(&entity.User{ID: "rc798-user", Email: rc798Email, Nickname: "RC798", Password: new("old-hash"),
		AccessToken: new("live-token"), IsActive: "1", Status: &status, IsSuperuser: &superuser}).Error; err != nil {
		t.Fatal(err)
	}
}

// setRC798Hook runs change on the row between the writer's read and its write.
func setRC798Hook(t *testing.T, change map[string]any) {
	t.Helper()
	previous := userWriteHook
	userWriteHook = func() {
		if err := dao.DB.Model(&entity.User{}).Where("id = ?", "rc798-user").Updates(change).Error; err != nil {
			t.Errorf("concurrent change: %v", err)
		}
	}
	t.Cleanup(func() { userWriteHook = previous })
}

// deactivateBetween is a deactivation that commits between the read and the write.
var deactivateBetween = map[string]any{"is_active": "0", "access_token": "INVALID_x"}

func loadRC798User(t *testing.T) entity.User {
	t.Helper()
	var user entity.User
	if err := dao.DB.Take(&user, "id = ?", "rc798-user").Error; err != nil {
		t.Fatal(err)
	}
	return user
}

func wantRC798StillDeactivated(t *testing.T, user entity.User) {
	t.Helper()
	if user.IsActive != "0" || user.AccessToken == nil || *user.AccessToken != "INVALID_x" {
		t.Fatalf("row after the write: is_active=%q access_token=%v; want the concurrent deactivation kept (0, INVALID_x)", user.IsActive, user.AccessToken)
	}
}

func TestRC798P7a_GrantAdminKeepsConcurrentDeactivation(t *testing.T) {
	seedRC798AdminUser(t, false)
	setRC798Hook(t, deactivateBetween)
	if err := NewService().GrantAdmin(t.Context(), rc798Email); err != nil {
		t.Fatal(err)
	}
	user := loadRC798User(t)
	wantRC798StillDeactivated(t, user)
	if user.IsSuperuser == nil || !*user.IsSuperuser || user.Password == nil || *user.Password != "old-hash" {
		t.Fatalf("is_superuser=%v password=%v; want true and the unchanged hash", user.IsSuperuser, user.Password)
	}
}

func TestRC798P7b_RevokeAdminKeepsConcurrentDeactivation(t *testing.T) {
	seedRC798AdminUser(t, true)
	setRC798Hook(t, deactivateBetween)
	if err := NewService().RevokeAdmin(t.Context(), rc798Email); err != nil {
		t.Fatal(err)
	}
	user := loadRC798User(t)
	wantRC798StillDeactivated(t, user)
	if user.IsSuperuser == nil || *user.IsSuperuser || user.Password == nil || *user.Password != "old-hash" {
		t.Fatalf("is_superuser=%v password=%v; want false and the unchanged hash", user.IsSuperuser, user.Password)
	}
}

func TestRC798P7c_ChangePasswordKeepsConcurrentDeactivation(t *testing.T) {
	seedRC798AdminUser(t, false)
	setRC798Hook(t, deactivateBetween)
	// Not base64, so DecryptPassword passes it through as plain text.
	const newPassword = "new pass!"
	if err := NewService().ChangePassword(t.Context(), "actor", rc798Email, newPassword); err != nil {
		t.Fatal(err)
	}
	user := loadRC798User(t)
	wantRC798StillDeactivated(t, user)
	if user.Password == nil || !common.CheckWerkzeugPassword(newPassword, *user.Password) {
		t.Fatalf("password %v; want the new hash", user.Password)
	}
	if user.IsSuperuser == nil || *user.IsSuperuser {
		t.Fatalf("is_superuser=%v; want false", user.IsSuperuser)
	}
}

func TestRC798P8_DeactivationKeepsConcurrentPasswordChange(t *testing.T) {
	seedRC798AdminUser(t, false)
	setRC798Hook(t, map[string]any{"password": "new-hash"})
	if err := NewService().UpdateUserActivateStatus(t.Context(), rc798Email, false); err != nil {
		t.Fatal(err)
	}
	user := loadRC798User(t)
	if user.Password == nil || *user.Password != "new-hash" {
		t.Fatalf("password %v; want the concurrent new-hash kept", user.Password)
	}
	if user.IsActive != "0" || user.AccessToken == nil || !strings.HasPrefix(*user.AccessToken, "INVALID_") {
		t.Fatalf("is_active=%q access_token=%v; want 0 and an INVALID_ token", user.IsActive, user.AccessToken)
	}
}
