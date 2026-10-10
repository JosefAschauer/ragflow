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
	"encoding/base64"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/testutil"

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
	if tenant.Name == nil || *tenant.Name != "Ops's Kingdom" {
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

			// Validated on every start, with or without --init-superuser.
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

func TestBootstrapPasswordFileWriteFailureStillCreatesTheAdmin(t *testing.T) {
	db, base, logs := setupBootstrapTest(t)
	// A regular file as the project base: its logs directory cannot be made.
	blocker := filepath.Join(base, "not-a-dir")
	if err := os.WriteFile(blocker, nil, 0o600); err != nil {
		t.Fatal(err)
	}
	t.Setenv(common.EnvRAGProjectBase, blocker)

	if err := (&Service{}).Bootstrap(true); err != nil {
		t.Fatalf("bootstrap: %v", err)
	}
	user := onlySuperuser(t, db)
	if user.Password == nil || verifiesBase64(user, "admin") {
		t.Fatal("admin created without a random password")
	}
	errorsLogged := logText(logs)
	if !strings.Contains(errorsLogged, "Failed to write the admin bootstrap password file "+filepath.Join(blocker, "logs", "admin_bootstrap_password.txt")) ||
		!strings.Contains(errorsLogged, "is NOT recoverable: delete the account and re-run with ADMIN_DEFAULT_PASSWORD set.") {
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
		t.Fatalf("users = %d without --init-superuser", n)
	}
	if _, err := os.Stat(filepath.Join(base, "logs")); !os.IsNotExist(err) {
		t.Fatalf("logs directory touched without --init-superuser: %v", err)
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
// default admin even when it is inactive: its missing tenant is backfilled.
func TestBootstrapBackfillsTheConfiguredAdminsTenant(t *testing.T) {
	db, _, _ := setupBootstrapTest(t)
	seedSuperuser(t, db, "u1", "admin@ragflow.io", "Root", "0", "1")
	seedSuperuser(t, db, "u2", "other@example.com", "other", "1", "1")
	// A membership without a tenant row: the fork checks the tenant row.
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
	if tenant.Name == nil || *tenant.Name != "Root's Kingdom" {
		t.Fatalf("tenant name = %v", tenant.Name)
	}
	var memberships []entity.UserTenant
	if err := db.Where("user_id = ? AND id <> ?", "u1", "m0").Find(&memberships).Error; err != nil {
		t.Fatal(err)
	}
	if len(memberships) != 1 || memberships[0].ID == "" || memberships[0].Role != "owner" || memberships[0].TenantID != "u1" {
		t.Fatalf("new memberships = %+v", memberships)
	}
	if n := countRows(t, db, &entity.Tenant{}); n != 1 {
		t.Fatalf("tenants = %d, want only the configured admin's", n)
	}
	if n := countRows(t, db, &entity.User{}); n != 2 {
		t.Fatalf("users = %d", n)
	}
}

func TestBootstrapKeepsAnExistingTenant(t *testing.T) {
	db, _, _ := setupBootstrapTest(t)
	seedSuperuser(t, db, "u1", "admin@ragflow.io", "admin", "1", "1")
	name := "kept"
	disabled := "0"
	if err := db.Create(&entity.Tenant{ID: "u1", Name: &name, Status: &disabled}).Error; err != nil {
		t.Fatal(err)
	}

	if err := (&Service{}).Bootstrap(true); err != nil {
		t.Fatalf("bootstrap: %v", err)
	}
	if n := countRows(t, db, &entity.Tenant{}); n != 1 {
		t.Fatalf("tenants = %d", n)
	}
	if n := countRows(t, db, &entity.UserTenant{}); n != 0 {
		t.Fatalf("memberships = %d", n)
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
