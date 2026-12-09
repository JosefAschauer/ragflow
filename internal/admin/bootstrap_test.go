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

package admin

import (
	"bytes"
	"crypto/rand"
	"encoding/base64"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"testing"
	"testing/iotest"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/testutil"
	"ragflow/internal/server"

	"go.uber.org/zap"
	"go.uber.org/zap/zaptest/observer"
	"gorm.io/gorm"
)

var bootstrapEnvNames = []string{
	envAdminDefaultPassword,
	common.EnvDefaultSuperuserPassword,
	common.EnvDefaultSuperuserNickname,
	common.EnvDefaultSuperuserEmail,
	common.EnvRAGProjectBase,
	common.EnvRAGDeployBase,
}

// setupBootstrapTest unsets every variable the bootstrap reads, points the
// project base at a temporary directory, swaps in an empty database and an
// observed logger, and returns the database, the project base and the logs.
func setupBootstrapTest(t *testing.T) (*gorm.DB, string, *observer.ObservedLogs) {
	t.Helper()
	for _, name := range bootstrapEnvNames {
		t.Setenv(name, "")
		if err := os.Unsetenv(name); err != nil {
			t.Fatalf("unset %s: %v", name, err)
		}
	}
	base := t.TempDir()
	t.Setenv(common.EnvRAGProjectBase, base)

	db := testutil.SetupTestDB(t, &entity.User{}, &entity.Tenant{}, &entity.UserTenant{})
	t.Cleanup(testutil.ReplaceDBForTest(t, db))

	core, logs := observer.New(zap.DebugLevel)
	oldLogger := common.Logger
	common.Logger = zap.New(core)
	t.Cleanup(func() { common.Logger = oldLogger })
	return db, base, logs
}

func superusers(t *testing.T, db *gorm.DB) []entity.User {
	t.Helper()
	var users []entity.User
	if err := db.Where("is_superuser = ?", true).Order("email").Find(&users).Error; err != nil {
		t.Fatalf("read superusers: %v", err)
	}
	return users
}

func onlySuperuser(t *testing.T, db *gorm.DB) entity.User {
	t.Helper()
	users := superusers(t, db)
	if len(users) != 1 {
		t.Fatalf("superusers = %d, want 1", len(users))
	}
	return users[0]
}

func countRows(t *testing.T, db *gorm.DB, model any) int64 {
	t.Helper()
	var n int64
	if err := db.Model(model).Count(&n).Error; err != nil {
		t.Fatalf("count: %v", err)
	}
	return n
}

// verifiesBase64 is the login check of both login paths: the stored werkzeug
// hash is of base64(<plain password>).
func verifiesBase64(user entity.User, password string) bool {
	return user.Password != nil &&
		common.CheckWerkzeugPassword(base64.StdEncoding.EncodeToString([]byte(password)), *user.Password)
}

func seedSuperuser(t *testing.T, db *gorm.DB, id, email, nickname, isActive, status string) {
	t.Helper()
	isSuperuser := true
	user := entity.User{
		ID:              id,
		Email:           email,
		Nickname:        nickname,
		IsActive:        isActive,
		IsAuthenticated: "1",
		IsAnonymous:     "0",
		Status:          &status,
		IsSuperuser:     &isSuperuser,
	}
	if err := db.Create(&user).Error; err != nil {
		t.Fatalf("seed superuser: %v", err)
	}
}

func logText(logs *observer.ObservedLogs) string {
	var b strings.Builder
	for _, entry := range logs.All() {
		b.WriteString(entry.Message)
		for _, field := range entry.Context {
			b.WriteString(" ")
			b.WriteString(field.String)
		}
		b.WriteString("\n")
	}
	return b.String()
}

func TestBootstrapIdentityFromEnv(t *testing.T) {
	db, _, _ := setupBootstrapTest(t)

	identity, err := loadBootstrapIdentity()
	if err != nil {
		t.Fatalf("defaults: %v", err)
	}
	if identity.nickname != "admin" || identity.email != "admin@ragflow.io" {
		t.Fatalf("defaults = %+v", identity)
	}

	// Stripped with Python's str.strip(): U+001C is whitespace there, not in Go.
	t.Setenv(common.EnvDefaultSuperuserNickname, "\u3000Ops\x1c")
	t.Setenv(common.EnvDefaultSuperuserEmail, " ops@example.com\t")
	t.Setenv(envAdminDefaultPassword, "pw")
	if err := (&Service{}).Bootstrap(true); err != nil {
		t.Fatalf("bootstrap: %v", err)
	}
	user := onlySuperuser(t, db)
	if user.Nickname != "Ops" || user.Email != "ops@example.com" {
		t.Fatalf("created %q <%q>, want Ops <ops@example.com>", user.Nickname, user.Email)
	}
	var tenant entity.Tenant
	if err := db.Where("id = ?", user.ID).Take(&tenant).Error; err != nil {
		t.Fatalf("tenant: %v", err)
	}
	// U+2018, as the fork's add_tenant_for_admin writes it (review_round6 B3).
	if tenant.Name == nil || *tenant.Name != "Ops\U00002018s Kingdom" {
		t.Fatalf("tenant name = %v", tenant.Name)
	}
}

func TestBootstrapRefusesBlankIdentity(t *testing.T) {
	for _, tc := range []struct {
		name, env, value, wantDefault string
	}{
		{"empty email", common.EnvDefaultSuperuserEmail, "", "'admin@ragflow.io'"},
		{"whitespace email", common.EnvDefaultSuperuserEmail, " \t\n", "'admin@ragflow.io'"},
		{"empty nickname", common.EnvDefaultSuperuserNickname, "", "'admin'"},
		{"whitespace nickname", common.EnvDefaultSuperuserNickname, "\u3000", "'admin'"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			db, _, logs := setupBootstrapTest(t)
			t.Setenv(tc.env, tc.value)
			t.Setenv(envAdminDefaultPassword, "pw")

			// Validated on every start, whether or not the default admin is created.
			for _, create := range []bool{false, true} {
				err := (&Service{}).Bootstrap(create)
				if err == nil {
					t.Fatalf("Bootstrap(%v) accepted %s=%q", create, tc.env, tc.value)
				}
				want := tc.env + " is set to whitespace-only value; either unset it (the default " + tc.wantDefault + " will be used)"
				if !strings.Contains(err.Error(), want) {
					t.Fatalf("error = %q, want it to contain %q", err, want)
				}
			}
			if n := countRows(t, db, &entity.User{}); n != 0 {
				t.Fatalf("users = %d after a refused start", n)
			}
			if logs.FilterLevelExact(zap.ErrorLevel).Len() == 0 {
				t.Fatal("refusal not logged at error level")
			}
		})
	}
}

func TestBootstrapPasswordPrecedence(t *testing.T) {
	unset := "\x00unset"
	for _, tc := range []struct {
		name, admin, superuser, want, wantEnv string
	}{
		{"admin first", "admin-pw", "superuser-pw", "admin-pw", envAdminDefaultPassword},
		{"superuser when admin unset", unset, "superuser-pw", "superuser-pw", common.EnvDefaultSuperuserPassword},
		{"empty admin falls through", "", "superuser-pw", "superuser-pw", common.EnvDefaultSuperuserPassword},
		{"raw whitespace kept", "  s3cret  ", unset, "  s3cret  ", envAdminDefaultPassword},
		{"whitespace-only kept", "   ", "superuser-pw", "   ", envAdminDefaultPassword},
	} {
		t.Run(tc.name, func(t *testing.T) {
			db, base, logs := setupBootstrapTest(t)
			if tc.admin != unset {
				t.Setenv(envAdminDefaultPassword, tc.admin)
			}
			if tc.superuser != unset {
				t.Setenv(common.EnvDefaultSuperuserPassword, tc.superuser)
			}

			if err := (&Service{}).Bootstrap(true); err != nil {
				t.Fatalf("bootstrap: %v", err)
			}
			user := onlySuperuser(t, db)
			if user.Email != "admin@ragflow.io" || user.Nickname != "admin" {
				t.Fatalf("created %q <%q>", user.Nickname, user.Email)
			}
			if !verifiesBase64(user, tc.want) {
				t.Fatalf("stored hash does not verify base64(%q)", tc.want)
			}
			if common.CheckWerkzeugPassword(tc.want, *user.Password) {
				t.Fatal("stored hash verifies the plain password; want base64(password)")
			}
			if verifiesBase64(user, "admin") {
				t.Fatal("stored hash verifies the literal admin")
			}
			if _, err := os.Stat(filepath.Join(base, "logs", bootstrapPasswordFileName)); !os.IsNotExist(err) {
				t.Fatalf("password file written for an env password: %v", err)
			}
			text := logText(logs)
			if !strings.Contains(text, "Created default superuser admin@ragflow.io with the password from "+tc.wantEnv+".") {
				t.Fatalf("log does not name %s:\n%s", tc.wantEnv, text)
			}
			if strings.Contains(text, "s3cret") || strings.Contains(text, "superuser-pw") || strings.Contains(text, "admin-pw") {
				t.Fatalf("log contains a password:\n%s", text)
			}
		})
	}
}

func TestBootstrapGeneratesARandomPasswordFile(t *testing.T) {
	db, base, logs := setupBootstrapTest(t)
	t.Setenv(envAdminDefaultPassword, "")
	t.Setenv(common.EnvDefaultSuperuserPassword, "")

	if err := (&Service{}).Bootstrap(true); err != nil {
		t.Fatalf("bootstrap: %v", err)
	}

	path := filepath.Join(base, "logs", "admin_bootstrap_password.txt")
	info, err := os.Stat(path)
	if err != nil {
		t.Fatalf("password file: %v", err)
	}
	if mode := info.Mode().Perm(); mode != 0o600 {
		t.Fatalf("password file mode = %o, want 600", mode)
	}
	content, err := os.ReadFile(path)
	if err != nil {
		t.Fatalf("read password file: %v", err)
	}
	if !strings.HasSuffix(string(content), "\n") {
		t.Fatalf("password file %q lacks the trailing newline", content)
	}
	password := strings.TrimSuffix(string(content), "\n")
	// secrets.token_urlsafe(18): 18 random bytes, URL-safe base64 without padding.
	if !regexp.MustCompile(`^[A-Za-z0-9_-]{24}$`).MatchString(password) {
		t.Fatalf("generated password %q is not token_urlsafe(18)", password)
	}

	user := onlySuperuser(t, db)
	if !verifiesBase64(user, password) {
		t.Fatal("stored hash does not verify base64(<file password>)")
	}

	warnings := logs.FilterLevelExact(zap.WarnLevel).All()
	if len(warnings) != 1 || !strings.Contains(warnings[0].Message, "was written once to "+path+" (mode 0600)") ||
		!strings.Contains(warnings[0].Message, "neither ADMIN_DEFAULT_PASSWORD nor DEFAULT_SUPERUSER_PASSWORD is set") {
		t.Fatalf("warnings = %+v", warnings)
	}
	if strings.Contains(logText(logs), password) {
		t.Fatal("log contains the generated password")
	}
	assertOnlyPasswordFile(t, filepath.Dir(path))

	// A second bootstrap of a fresh database draws a new password.
	for _, model := range []any{&entity.User{}, &entity.Tenant{}, &entity.UserTenant{}} {
		if err := db.Session(&gorm.Session{AllowGlobalUpdate: true}).Delete(model).Error; err != nil {
			t.Fatalf("clear table: %v", err)
		}
	}
	if err := (&Service{}).Bootstrap(true); err != nil {
		t.Fatalf("second bootstrap: %v", err)
	}
	second, err := os.ReadFile(path)
	if err != nil {
		t.Fatalf("read password file: %v", err)
	}
	if string(second) == string(content) {
		t.Fatal("second bootstrap reused the password")
	}
}

// secrets.token_urlsafe(18) on every draw: 24 characters of the URL-safe
// alphabet, never padded, never repeated.
func TestBootstrapRandomPasswordIsTokenURLSafe18(t *testing.T) {
	setupBootstrapTest(t)
	shape := regexp.MustCompile(`^[A-Za-z0-9_-]{24}$`)
	seen := map[string]bool{}
	for i := 0; i < 256; i++ {
		password, envName, err := resolveBootstrapPassword()
		if err != nil || envName != "" {
			t.Fatalf("draw %d: env %q, err %v", i, envName, err)
		}
		if !shape.MatchString(password) || seen[password] {
			t.Fatalf("draw %d: %q (repeated: %v)", i, password, seen[password])
		}
		seen[password] = true
	}
}

func TestBootstrapPasswordFileLocation(t *testing.T) {
	t.Run("RAG_PROJECT_BASE before RAG_DEPLOY_BASE", func(t *testing.T) {
		_, base, _ := setupBootstrapTest(t)
		t.Setenv(common.EnvRAGDeployBase, t.TempDir())
		if got, want := bootstrapPasswordPath(), filepath.Join(base, "logs", "admin_bootstrap_password.txt"); got != want {
			t.Fatalf("path = %q, want %q", got, want)
		}
	})
	t.Run("RAG_DEPLOY_BASE", func(t *testing.T) {
		setupBootstrapTest(t)
		deploy := t.TempDir()
		t.Setenv(common.EnvRAGProjectBase, "")
		t.Setenv(common.EnvRAGDeployBase, deploy)
		if got, want := bootstrapPasswordPath(), filepath.Join(deploy, "logs", "admin_bootstrap_password.txt"); got != want {
			t.Fatalf("path = %q, want %q", got, want)
		}
	})
	t.Run("working directory", func(t *testing.T) {
		setupBootstrapTest(t)
		cwd := t.TempDir()
		t.Chdir(cwd)
		if err := os.Unsetenv(common.EnvRAGProjectBase); err != nil {
			t.Fatal(err)
		}
		got := bootstrapPasswordPath()
		if want := filepath.Join(cwd, "logs", "admin_bootstrap_password.txt"); got != want {
			t.Fatalf("path = %q, want %q", got, want)
		}
	})
}

// The password file is written before the account: a failed write refuses the
// start and creates no row, so no superuser exists whose password nobody knows.
func TestBootstrapPasswordFileWriteFailureRefusesTheAdmin(t *testing.T) {
	db, base, logs := setupBootstrapTest(t)
	// A regular file as the project base: its logs directory cannot be made.
	blocker := filepath.Join(base, "not-a-dir")
	if err := os.WriteFile(blocker, nil, 0o600); err != nil {
		t.Fatal(err)
	}
	t.Setenv(common.EnvRAGProjectBase, blocker)

	err := (&Service{}).Bootstrap(true)
	if err == nil || err.Error() != "can't init admin: the bootstrap password file could not be written" {
		t.Fatalf("error = %v", err)
	}
	for _, model := range []any{&entity.User{}, &entity.Tenant{}, &entity.UserTenant{}} {
		if n := countRows(t, db, model); n != 0 {
			t.Fatalf("%T rows = %d after a failed password file write", model, n)
		}
	}
	errorsLogged := logText(logs)
	if !strings.Contains(errorsLogged, "Failed to write the admin bootstrap password file "+filepath.Join(blocker, "logs", "admin_bootstrap_password.txt")) ||
		!strings.Contains(errorsLogged, "and the bootstrap password file could not be written. No superuser was created: "+
			"make the logs directory writable or set ADMIN_DEFAULT_PASSWORD, then restart.") {
		t.Fatalf("log:\n%s", errorsLogged)
	}
	if strings.Contains(errorsLogged, "NOT recoverable") || strings.Contains(errorsLogged, "Added tenant") {
		t.Fatalf("log:\n%s", errorsLogged)
	}
	if logs.FilterLevelExact(zap.WarnLevel).Len() != 0 {
		t.Fatal("success warning logged for a failed write")
	}
}

func TestBootstrapNeedsInitSuperuserToCreate(t *testing.T) {
	db, base, _ := setupBootstrapTest(t)
	if err := (&Service{}).Bootstrap(false); err != nil {
		t.Fatalf("bootstrap: %v", err)
	}
	if n := countRows(t, db, &entity.User{}); n != 0 {
		t.Fatalf("users = %d without createDefaultAdmin", n)
	}
	if _, err := os.Stat(filepath.Join(base, "logs")); !os.IsNotExist(err) {
		t.Fatalf("logs directory touched without createDefaultAdmin: %v", err)
	}
}

func TestBootstrapRefusesWhenNoSuperuserIsActive(t *testing.T) {
	db, _, _ := setupBootstrapTest(t)
	seedSuperuser(t, db, "u1", "admin@ragflow.io", "admin", "0", "1")
	seedSuperuser(t, db, "u2", "other@example.com", "other", "0", "1")

	err := (&Service{}).Bootstrap(true)
	if err == nil || !strings.Contains(err.Error(), "no active admin. Please update 'is_active' in db manually") {
		t.Fatalf("error = %v", err)
	}
	if n := countRows(t, db, &entity.Tenant{}); n != 0 {
		t.Fatalf("tenants = %d", n)
	}
}

// One active superuser is enough, and the configured email's row is the
// default admin even when it is inactive: its missing tenant is backfilled
// beside the owner membership it still has, which is not duplicated.
func TestBootstrapBackfillsTheConfiguredAdminsTenant(t *testing.T) {
	db, _, logs := setupBootstrapTest(t)
	seedSuperuser(t, db, "u1", "admin@ragflow.io", "Root", "0", "1")
	seedSuperuser(t, db, "u2", "other@example.com", "other", "1", "1")
	// A membership without a tenant row.
	status := "1"
	if err := db.Create(&entity.UserTenant{ID: "m0", UserID: "u1", TenantID: "u1", Role: "owner", InvitedBy: "u1", Status: &status}).Error; err != nil {
		t.Fatal(err)
	}

	if err := (&Service{}).Bootstrap(true); err != nil {
		t.Fatalf("bootstrap: %v", err)
	}
	var tenant entity.Tenant
	if err := db.Where("id = ?", "u1").Take(&tenant).Error; err != nil {
		t.Fatalf("tenant not backfilled: %v", err)
	}
	if tenant.Name == nil || *tenant.Name != "Root\U00002018s Kingdom" {
		t.Fatalf("tenant name = %v", tenant.Name)
	}
	if n := countRows(t, db, &entity.UserTenant{}); n != 1 {
		t.Fatalf("memberships = %d, want only m0", n)
	}
	if text := logText(logs); !strings.Contains(text, "Added tenant for email: admin@ragflow.io") || strings.Contains(text, "Added owner membership") {
		t.Fatalf("log:\n%s", text)
	}
	if n := countRows(t, db, &entity.Tenant{}); n != 1 {
		t.Fatalf("tenants = %d, want only the configured admin's", n)
	}
	if n := countRows(t, db, &entity.User{}); n != 2 {
		t.Fatalf("users = %d", n)
	}
}

// An existing tenant is kept as it is (even disabled), and its missing owner
// membership is added.
func TestBootstrapKeepsAnExistingTenant(t *testing.T) {
	db, _, logs := setupBootstrapTest(t)
	seedSuperuser(t, db, "u1", "admin@ragflow.io", "admin", "1", "1")
	name := "kept"
	disabled := "0"
	if err := db.Create(&entity.Tenant{ID: "u1", Name: &name, Status: &disabled}).Error; err != nil {
		t.Fatal(err)
	}

	if err := (&Service{}).Bootstrap(true); err != nil {
		t.Fatalf("bootstrap: %v", err)
	}
	var tenant entity.Tenant
	if err := db.Where("id = ?", "u1").Take(&tenant).Error; err != nil || countRows(t, db, &entity.Tenant{}) != 1 {
		t.Fatalf("tenant: %v", err)
	}
	if tenant.Name == nil || *tenant.Name != "kept" || tenant.Status == nil || *tenant.Status != "0" {
		t.Fatalf("tenant changed: %+v", tenant)
	}
	var memberships []entity.UserTenant
	if err := db.Find(&memberships).Error; err != nil {
		t.Fatal(err)
	}
	if len(memberships) != 1 || memberships[0].ID == "" || memberships[0].Role != "owner" || memberships[0].TenantID != "u1" || memberships[0].UserID != "u1" {
		t.Fatalf("memberships = %+v", memberships)
	}
	if text := logText(logs); strings.Contains(text, "Added tenant") || !strings.Contains(text, "Added owner membership of tenant u1 for email: admin@ragflow.io") {
		t.Fatalf("log:\n%s", text)
	}
}

func seedMembership(t *testing.T, db *gorm.DB, id, tenantID, userID, role, status string) {
	t.Helper()
	if err := db.Create(&entity.UserTenant{ID: id, TenantID: tenantID, UserID: userID, InvitedBy: tenantID, Role: role, Status: &status}).Error; err != nil {
		t.Fatal(err)
	}
}

func seedTenant(t *testing.T, db *gorm.DB, id string) {
	t.Helper()
	name := "kept"
	if err := db.Create(&entity.Tenant{ID: id, Name: &name}).Error; err != nil {
		t.Fatal(err)
	}
}

// The configured admin's own membership is read by (tenant_id, user_id), with
// no status filter, as the fork's add_tenant_for_admin: whatever is missing is
// added, and a membership under another role only is logged, not repaired.
func TestBootstrapRepairsTheAdminsOwnerMembership(t *testing.T) {
	for _, tc := range []struct {
		name            string
		tenant          bool
		memberships     [][4]string // id, tenant, user, role
		status          string
		wantMemberships int64
		wantOwnerAdded  bool
		wantTenantAdded bool
		wantRoleLog     string
	}{
		{name: "C2 nothing", wantMemberships: 1, wantOwnerAdded: true, wantTenantAdded: true},
		{name: "C5 everything", tenant: true, memberships: [][4]string{{"m1", "u1", "u1", "owner"}}, wantMemberships: 1},
		{name: "C7 owner membership disabled", tenant: true, memberships: [][4]string{{"m1", "u1", "u1", "owner"}}, status: "0", wantMemberships: 1},
		{name: "C8 another user's membership of the admin's tenant", tenant: true, memberships: [][4]string{{"m1", "u1", "u2", "normal"}}, wantMemberships: 2, wantOwnerAdded: true},
		{name: "C9 the admin's membership of another tenant", tenant: true, memberships: [][4]string{{"m1", "t9", "u1", "owner"}}, wantMemberships: 2, wantOwnerAdded: true},
		// rc3's unique (user_id, tenant_id) index allows one membership of a
		// user in a tenant, so "another role only" is that one row.
		{name: "C4 another role only", tenant: true, memberships: [][4]string{{"m1", "u1", "u1", "admin"}}, wantMemberships: 1,
			wantRoleLog: "Admin admin@ragflow.io has no 'owner' membership of its own tenant u1 (found roles: ['admin']); fix the user_tenant row manually."},
	} {
		t.Run(tc.name, func(t *testing.T) {
			db, _, logs := setupBootstrapTest(t)
			seedSuperuser(t, db, "u1", "admin@ragflow.io", "admin", "1", "1")
			if tc.tenant {
				seedTenant(t, db, "u1")
			}
			status := tc.status
			if status == "" {
				status = "1"
			}
			for _, m := range tc.memberships {
				seedMembership(t, db, m[0], m[1], m[2], m[3], status)
			}

			if err := (&Service{}).Bootstrap(true); err != nil {
				t.Fatalf("bootstrap: %v", err)
			}
			if n := countRows(t, db, &entity.UserTenant{}); n != tc.wantMemberships {
				t.Fatalf("memberships = %d, want %d", n, tc.wantMemberships)
			}
			if n := countRows(t, db, &entity.Tenant{}); n != 1 {
				t.Fatalf("tenants = %d", n)
			}
			if tc.wantOwnerAdded {
				var owner entity.UserTenant
				if err := db.Where("tenant_id = ? AND user_id = ? AND role = ?", "u1", "u1", "owner").Take(&owner).Error; err != nil {
					t.Fatalf("owner membership: %v", err)
				}
			}
			text := logText(logs)
			if strings.Contains(text, "Added owner membership") != tc.wantOwnerAdded || strings.Contains(text, "Added tenant") != tc.wantTenantAdded {
				t.Fatalf("log:\n%s", text)
			}
			if tc.wantRoleLog == "" && strings.Contains(text, "has no 'owner' membership") {
				t.Fatalf("role log for an owner membership:\n%s", text)
			}
			if tc.wantRoleLog != "" && !strings.Contains(text, tc.wantRoleLog) {
				t.Fatalf("log:\n%s\nwant %s", text, tc.wantRoleLog)
			}
		})
	}
}

func TestBootstrapRefusesAConfiguredEmailNoSuperuserHas(t *testing.T) {
	for _, tc := range []struct {
		name, status string
	}{
		{"valid row", "1"},
		// The fork counts every superuser row, whatever its status.
		{"deleted row", "0"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			db, base, logs := setupBootstrapTest(t)
			t.Setenv(envAdminDefaultPassword, "pw")
			seedSuperuser(t, db, "u1", "b@example.com", "b", "1", tc.status)
			seedSuperuser(t, db, "u2", "a@example.com", "a", "1", tc.status)
			// Exact match: the fork compares emails in Python, not in SQL.
			seedSuperuser(t, db, "u3", "Admin@ragflow.io", "c", "1", tc.status)

			err := (&Service{}).Bootstrap(true)
			if err == nil || !strings.Contains(err.Error(), "active superuser(s) exist but none match DEFAULT_SUPERUSER_EMAIL ('admin@ragflow.io')") {
				t.Fatalf("error = %v", err)
			}
			if !strings.Contains(logText(logs), "existing admin emails: ['Admin@ragflow.io', 'a@example.com', 'b@example.com']") {
				t.Fatalf("log:\n%s", logText(logs))
			}
			if n := countRows(t, db, &entity.User{}); n != 3 {
				t.Fatalf("users = %d", n)
			}
			if n := countRows(t, db, &entity.Tenant{}); n != 0 {
				t.Fatalf("tenants = %d", n)
			}
			if _, err := os.Stat(filepath.Join(base, "logs")); !os.IsNotExist(err) {
				t.Fatalf("logs directory touched: %v", err)
			}
		})
	}
}

func TestBootstrapCreatedMembershipHasAnID(t *testing.T) {
	db, _, _ := setupBootstrapTest(t)
	t.Setenv(envAdminDefaultPassword, "pw")
	if err := (&Service{}).Bootstrap(true); err != nil {
		t.Fatalf("bootstrap: %v", err)
	}
	user := onlySuperuser(t, db)
	var memberships []entity.UserTenant
	if err := db.Find(&memberships).Error; err != nil {
		t.Fatal(err)
	}
	if len(memberships) != 1 || memberships[0].ID == "" || memberships[0].UserID != user.ID ||
		memberships[0].TenantID != user.ID || memberships[0].Role != "owner" {
		t.Fatalf("memberships = %+v", memberships)
	}
}

// assertOnlyPasswordFile fails when the logs directory holds anything but the
// password file, such as a temporary file left behind.
func assertOnlyPasswordFile(t *testing.T, dir string) {
	t.Helper()
	entries, err := os.ReadDir(dir)
	if err != nil {
		t.Fatal(err)
	}
	if len(entries) != 1 || entries[0].Name() != bootstrapPasswordFileName {
		names := make([]string, 0, len(entries))
		for _, entry := range entries {
			names = append(names, entry.Name())
		}
		t.Fatalf("logs directory holds %v, want only %s", names, bootstrapPasswordFileName)
	}
}

// readGeneratedPassword returns the password of a regular 0600 password file.
func readGeneratedPassword(t *testing.T, path string) string {
	t.Helper()
	info, err := os.Lstat(path)
	if err != nil {
		t.Fatalf("password file: %v", err)
	}
	if !info.Mode().IsRegular() || info.Mode().Perm() != 0o600 {
		t.Fatalf("password file mode = %v, want a regular 0600 file", info.Mode())
	}
	content, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	if !strings.HasSuffix(string(content), "\n") {
		t.Fatalf("password file %q lacks the trailing newline", content)
	}
	return strings.TrimSuffix(string(content), "\n")
}

// The password file is a new 0600 file renamed over the target: a symlink
// there is replaced, not written through, and an existing file's mode is not
// kept.
func TestBootstrapPasswordFileReplacesWhatThePathNames(t *testing.T) {
	for _, tc := range []struct {
		name    string
		prepare func(t *testing.T, path string) (check func(t *testing.T, password string))
	}{
		{"symlink to an existing file", func(t *testing.T, path string) func(*testing.T, string) {
			victim := filepath.Join(t.TempDir(), "victim")
			if err := os.WriteFile(victim, []byte("victim\n"), 0o644); err != nil {
				t.Fatal(err)
			}
			if err := os.Symlink(victim, path); err != nil {
				t.Fatal(err)
			}
			return func(t *testing.T, password string) {
				content, err := os.ReadFile(victim)
				if err != nil {
					t.Fatal(err)
				}
				info, err := os.Stat(victim)
				if err != nil {
					t.Fatal(err)
				}
				if string(content) != "victim\n" || info.Mode().Perm() != 0o644 {
					t.Fatalf("symlink target changed: %q, mode %o", content, info.Mode().Perm())
				}
			}
		}},
		{"dangling symlink", func(t *testing.T, path string) func(*testing.T, string) {
			victim := filepath.Join(t.TempDir(), "victim")
			if err := os.Symlink(victim, path); err != nil {
				t.Fatal(err)
			}
			return func(t *testing.T, password string) {
				if _, err := os.Lstat(victim); !os.IsNotExist(err) {
					t.Fatalf("password written through a dangling symlink: %v", err)
				}
			}
		}},
		{"existing 0644 file", func(t *testing.T, path string) func(*testing.T, string) {
			if err := os.WriteFile(path, []byte("stale\n"), 0o644); err != nil {
				t.Fatal(err)
			}
			if err := os.Chmod(path, 0o644); err != nil {
				t.Fatal(err)
			}
			return func(t *testing.T, password string) {
				if password == "stale" {
					t.Fatal("existing file content kept")
				}
			}
		}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			db, base, _ := setupBootstrapTest(t)
			logsDir := filepath.Join(base, "logs")
			if err := os.MkdirAll(logsDir, 0o755); err != nil {
				t.Fatal(err)
			}
			path := filepath.Join(logsDir, bootstrapPasswordFileName)
			check := tc.prepare(t, path)

			if err := (&Service{}).Bootstrap(true); err != nil {
				t.Fatalf("bootstrap: %v", err)
			}
			password := readGeneratedPassword(t, path)
			if !verifiesBase64(onlySuperuser(t, db), password) {
				t.Fatal("stored hash does not verify base64(<file password>)")
			}
			check(t, password)
			assertOnlyPasswordFile(t, logsDir)
		})
	}
}

func TestBootstrapPasswordFileFailedReplaceLeavesNoTemporaryFile(t *testing.T) {
	db, base, logs := setupBootstrapTest(t)
	logsDir := filepath.Join(base, "logs")
	path := filepath.Join(logsDir, bootstrapPasswordFileName)
	// A non-empty directory at the target: the rename over it fails.
	if err := os.MkdirAll(filepath.Join(path, "kept"), 0o755); err != nil {
		t.Fatal(err)
	}

	if err := (&Service{}).Bootstrap(true); err == nil {
		t.Fatal("bootstrap succeeded without its password file")
	}
	if n := countRows(t, db, &entity.User{}); n != 0 {
		t.Fatalf("users = %d after a failed password file write", n)
	}
	if !strings.Contains(logText(logs), "Failed to write the admin bootstrap password file "+path) {
		t.Fatalf("log:\n%s", logText(logs))
	}
	if _, err := os.Stat(filepath.Join(path, "kept")); err != nil {
		t.Fatalf("target directory changed: %v", err)
	}
	assertOnlyPasswordFile(t, logsDir)
}

// The rename is made durable: its directory is synced once the file is in
// place, and the parent of a logs directory the write created. A failed
// directory sync leaves the file in place and only logs (review_round6 B1).
func TestBootstrapPasswordFileSyncsItsDirectory(t *testing.T) {
	for _, tc := range []struct {
		name               string
		existing, failSync bool
	}{
		{"existing logs directory", true, false},
		{"created logs directory", false, false},
		{"failed directory sync", true, true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			db, base, logs := setupBootstrapTest(t)
			logsDir := filepath.Join(base, "logs")
			path := filepath.Join(logsDir, bootstrapPasswordFileName)
			if tc.existing {
				if err := os.MkdirAll(logsDir, 0o755); err != nil {
					t.Fatal(err)
				}
			}
			var synced []string
			previous := syncBootstrapDir
			syncBootstrapDir = func(dir string) error {
				if _, err := os.Stat(path); err != nil {
					t.Errorf("%s synced before the file is in place: %v", dir, err)
				}
				synced = append(synced, dir)
				if tc.failSync {
					return errors.New("sync refused")
				}
				return syncDir(dir)
			}
			t.Cleanup(func() { syncBootstrapDir = previous })

			if err := (&Service{}).Bootstrap(true); err != nil {
				t.Fatalf("bootstrap: %v", err)
			}
			onlySuperuser(t, db)
			want := []string{logsDir}
			if !tc.existing {
				want = append(want, base)
			}
			if strings.Join(synced, "|") != strings.Join(want, "|") {
				t.Errorf("synced %q, want %q", synced, want)
			}
			if _, err := os.Stat(path); err != nil {
				t.Errorf("password file: %v", err)
			}
			text := logText(logs)
			if tc.failSync != strings.Contains(text, "Failed to sync the directory "+logsDir+" of the admin bootstrap password file: sync refused") ||
				strings.Contains(text, "Failed to write the admin bootstrap password file") {
				t.Errorf("log:\n%s", text)
			}
		})
	}
}

// User, tenant and membership are created in one transaction after the
// password file: a failed tenant step leaves no superuser and a file whose
// password belongs to no account, and the next start replaces both.
func TestBootstrapTenantFailureLeavesNoSuperuser(t *testing.T) {
	for _, tc := range []struct {
		name  string
		table any
	}{
		{"tenant", &entity.Tenant{}},
		{"membership", &entity.UserTenant{}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			db, base, logs := setupBootstrapTest(t)
			path := filepath.Join(base, "logs", bootstrapPasswordFileName)
			if err := db.Migrator().DropTable(tc.table); err != nil {
				t.Fatal(err)
			}

			err := (&Service{}).Bootstrap(true)
			if err == nil || !strings.HasPrefix(err.Error(), "failed to add tenant for admin: ") {
				t.Fatalf("error = %v", err)
			}
			if err := db.AutoMigrate(tc.table); err != nil {
				t.Fatal(err)
			}
			for _, model := range []any{&entity.User{}, &entity.Tenant{}, &entity.UserTenant{}} {
				if n := countRows(t, db, model); n != 0 {
					t.Fatalf("%T rows = %d after a failed tenant step", model, n)
				}
			}
			first := readGeneratedPassword(t, path)
			if text := logText(logs); strings.Contains(text, "Added tenant for email") || strings.Contains(text, "Added owner membership") {
				t.Fatalf("rows logged as added for a failed start:\n%s", text)
			}
			if logs.FilterLevelExact(zap.WarnLevel).Len() != 0 {
				t.Fatal("success warning logged for a failed start")
			}

			if err := (&Service{}).Bootstrap(true); err != nil {
				t.Fatalf("next start: %v", err)
			}
			second := readGeneratedPassword(t, path)
			if second == first {
				t.Fatal("the next start kept the failed start's password")
			}
			if !verifiesBase64(onlySuperuser(t, db), second) {
				t.Fatal("stored hash does not verify base64(<file password>)")
			}
		})
	}
}

// The backfilled tenant and its membership are one transaction too.
func TestBootstrapBackfillFailureLeavesNoTenant(t *testing.T) {
	db, _, _ := setupBootstrapTest(t)
	seedSuperuser(t, db, "u1", "admin@ragflow.io", "admin", "1", "1")
	if err := db.Migrator().DropTable(&entity.UserTenant{}); err != nil {
		t.Fatal(err)
	}

	if err := (&Service{}).Bootstrap(true); err == nil {
		t.Fatal("backfill succeeded without a membership table")
	}
	if err := db.AutoMigrate(&entity.UserTenant{}); err != nil {
		t.Fatal(err)
	}
	if n := countRows(t, db, &entity.Tenant{}); n != 0 {
		t.Fatalf("tenants = %d after a failed membership step", n)
	}

	if err := (&Service{}).Bootstrap(true); err != nil {
		t.Fatalf("next start: %v", err)
	}
	if n := countRows(t, db, &entity.Tenant{}); n != 1 {
		t.Fatalf("tenants = %d", n)
	}
	if n := countRows(t, db, &entity.UserTenant{}); n != 1 {
		t.Fatalf("memberships = %d", n)
	}
}

// A database error on the tenant lookup refuses the start (the fork's
// get_by_id swallows it and inserts).
func TestBootstrapRefusesOnATenantLookupError(t *testing.T) {
	db, _, _ := setupBootstrapTest(t)
	seedSuperuser(t, db, "u1", "admin@ragflow.io", "admin", "1", "1")
	if err := db.Migrator().DropTable(&entity.Tenant{}); err != nil {
		t.Fatal(err)
	}

	err := (&Service{}).Bootstrap(true)
	if err == nil || !strings.HasPrefix(err.Error(), "failed to read the default admin's tenant: ") {
		t.Fatalf("error = %v", err)
	}
	if n := countRows(t, db, &entity.UserTenant{}); n != 0 {
		t.Fatalf("memberships = %d after a refused start", n)
	}
}

// The generated password is read from crypto/rand, and a failing source
// refuses the start instead of creating an admin.
func TestBootstrapPasswordComesFromCryptoRand(t *testing.T) {
	db, _, _ := setupBootstrapTest(t)
	if bootstrapRandom != rand.Reader {
		t.Fatal("bootstrap password source is not crypto/rand.Reader")
	}
	t.Cleanup(func() { bootstrapRandom = rand.Reader })

	fixed := []byte("0123456789abcdefgh")
	bootstrapRandom = bytes.NewReader(fixed)
	password, envName, err := resolveBootstrapPassword()
	if err != nil || envName != "" {
		t.Fatalf("env %q, err %v", envName, err)
	}
	if want := base64.RawURLEncoding.EncodeToString(fixed); password != want {
		t.Fatalf("password = %q, want %q from the source's 18 bytes", password, want)
	}

	bootstrapRandom = iotest.ErrReader(errors.New("no entropy"))
	err = (&Service{}).Bootstrap(true)
	if err == nil || err.Error() != "generate bootstrap password: no entropy" {
		t.Fatalf("error = %v", err)
	}
	if n := countRows(t, db, &entity.User{}); n != 0 {
		t.Fatalf("users = %d without a password", n)
	}
}

// The admin environment listing shows DEFAULT_SUPERUSER_EMAIL as
// os.getenv(name, default) returns it (raw, not stripped) and never a password.
func TestAdminEnvironmentsListTheSuperuserEmailButNoPassword(t *testing.T) {
	setupBootstrapTest(t)
	cfg := filepath.Join(t.TempDir(), "service_conf.yaml")
	if err := os.WriteFile(cfg, []byte("general: {}\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	// server.Init replaces the global configuration that newOwnerTenant reads;
	// it must not outlive this test (review_round6 B2).
	before := server.GetConfig()
	t.Cleanup(func() {
		if server.GetConfig() != before {
			t.Error("server.Init's configuration outlives the test")
		}
	})
	t.Cleanup(server.SaveConfig())
	if err := server.Init(cfg); err != nil {
		t.Fatalf("server.Init: %v", err)
	}
	t.Setenv(envAdminDefaultPassword, "admin-pw-sentinel")
	t.Setenv(common.EnvDefaultSuperuserPassword, "superuser-pw-sentinel")

	unset := "\x00unset"
	for _, tc := range []struct{ name, email, want string }{
		{"unset", unset, "admin@ragflow.io"},
		{"raw", " Ops@Example.com\t", " Ops@Example.com\t"},
		{"empty", "", ""},
	} {
		t.Run(tc.name, func(t *testing.T) {
			if tc.email != unset {
				t.Setenv(common.EnvDefaultSuperuserEmail, tc.email)
			}
			envs, err := (&Service{}).ListEnvironments()
			if err != nil {
				t.Fatal(err)
			}
			var emails []any
			for _, env := range envs {
				if env["env"] == "DEFAULT_SUPERUSER_EMAIL" {
					emails = append(emails, env["value"])
				}
			}
			if len(emails) != 1 || emails[0] != tc.want {
				t.Fatalf("DEFAULT_SUPERUSER_EMAIL entries = %q, want [%q]", emails, tc.want)
			}
			if listed := fmt.Sprint(envs); strings.Contains(listed, "sentinel") || strings.Contains(listed, "PASSWORD") {
				t.Fatalf("listing exposes a password: %s", listed)
			}
		})
	}
}

// A refused insert of the tenant or the membership rolls the whole start back.
func TestBootstrapRefusedInsertLeavesNoSuperuser(t *testing.T) {
	for _, table := range []string{"tenant", "user_tenant"} {
		t.Run(table, func(t *testing.T) {
			db, _, _ := setupBootstrapTest(t)
			if err := db.Exec("CREATE TRIGGER refuse_insert BEFORE INSERT ON " + table + " BEGIN SELECT RAISE(ABORT, 'refused'); END").Error; err != nil {
				t.Fatal(err)
			}
			err := (&Service{}).Bootstrap(true)
			if err == nil || !strings.HasPrefix(err.Error(), "failed to add tenant for admin: ") {
				t.Fatalf("error = %v", err)
			}
			for _, model := range []any{&entity.User{}, &entity.Tenant{}, &entity.UserTenant{}} {
				if n := countRows(t, db, model); n != 0 {
					t.Fatalf("%T rows = %d after a refused insert", model, n)
				}
			}
		})
	}
}

// C6: with the tenant in place, a failed membership read stops the start.
func TestBootstrapRefusesOnAMembershipLookupError(t *testing.T) {
	db, _, _ := setupBootstrapTest(t)
	seedSuperuser(t, db, "u1", "admin@ragflow.io", "admin", "1", "1")
	seedTenant(t, db, "u1")
	if err := db.Migrator().DropTable(&entity.UserTenant{}); err != nil {
		t.Fatal(err)
	}
	err := (&Service{}).Bootstrap(true)
	if err == nil || !strings.HasPrefix(err.Error(), "failed to read the default admin's membership: ") {
		t.Fatalf("error = %v", err)
	}
}

// The tenant's default models live on its owner membership (D15 option A): every
// admin writer of a user's own tenant leaves the owner row the reader rule
// (dao.TenantDefaultModels) finds: the bootstrap with nothing yet, the
// bootstrap of an existing tenant without its membership, and CreateUser.
func TestAdminWritersLeaveTheOwnerRowTheDefaultsReaderFinds(t *testing.T) {
	ownerRow := func(t *testing.T, db *gorm.DB, tenantID string) {
		t.Helper()
		owner, err := dao.TenantDefaultModels(t.Context(), db, tenantID)
		if err != nil || owner.ID == "" || owner.Role != "owner" || owner.UserID != tenantID {
			t.Fatalf("tenant %s defaults row = %+v, %v; want its owner membership", tenantID, owner, err)
		}
	}
	for _, tenantExists := range []bool{false, true} {
		t.Run(fmt.Sprintf("bootstrap tenant=%v", tenantExists), func(t *testing.T) {
			db, _, _ := setupBootstrapTest(t)
			seedSuperuser(t, db, "u1", "admin@ragflow.io", "admin", "1", "1")
			if tenantExists {
				seedTenant(t, db, "u1")
			}
			if err := (&Service{}).Bootstrap(true); err != nil {
				t.Fatal(err)
			}
			ownerRow(t, db, "u1")
		})
	}
	t.Run("CreateUser", func(t *testing.T) {
		db, _, _ := setupBootstrapTest(t)
		if err := db.AutoMigrate(&entity.File{}); err != nil {
			t.Fatal(err)
		}
		created, err := NewService().CreateUser(t.Context(), "new@example.com", "plain-password", "user", "")
		if err != nil {
			t.Fatal(err)
		}
		var user entity.User
		if err := db.Where("email = ?", "new@example.com").Take(&user).Error; err != nil {
			t.Fatalf("created %v: %v", created, err)
		}
		ownerRow(t, db, user.ID)
	})
}
