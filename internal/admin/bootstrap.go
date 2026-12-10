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
	"crypto/rand"
	"encoding/base64"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"sort"
	"strings"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/pyvalue"
	"ragflow/internal/utility"

	"gorm.io/gorm"
)

// The default superuser follows the fork's admin server (admin/server/auth.py).
// Nickname and email come from the environment, stripped; a set but blank
// value is a startup error. The password is never the literal "admin": it is
// ADMIN_DEFAULT_PASSWORD, then DEFAULT_SUPERUSER_PASSWORD (raw, an empty value
// counts as unset), then a random password written once to a 0600 file under
// the logs directory. The admin panel manages sandbox providers, including
// host-level execution, so a guessable default would be host code execution.
const (
	envAdminDefaultPassword = "ADMIN_DEFAULT_PASSWORD"

	defaultSuperuserNickname = "admin"
	defaultSuperuserEmail    = "admin@ragflow.io"

	bootstrapPasswordFileName = "admin_bootstrap_password.txt"
)

type bootstrapIdentity struct {
	nickname string
	email    string
}

// envOrDefault is Python's os.getenv(name, default): the default applies only
// when the variable is unset.
func envOrDefault(name, def string) string {
	if value, ok := os.LookupEnv(name); ok {
		return value
	}
	return def
}

func requiredEnvStripped(name, def string) (string, error) {
	stripped := pyvalue.Strip(envOrDefault(name, def))
	if stripped == "" {
		msg := fmt.Sprintf("admin server: %s is set to whitespace-only value; either unset it (the default %s will be used) or provide a real value",
			name, pyvalue.StrRepr(def))
		logBootstrapError(msg)
		return "", errors.New(msg)
	}
	return stripped, nil
}

func loadBootstrapIdentity() (bootstrapIdentity, error) {
	nickname, err := requiredEnvStripped(common.EnvDefaultSuperuserNickname, defaultSuperuserNickname)
	if err != nil {
		return bootstrapIdentity{}, err
	}
	email, err := requiredEnvStripped(common.EnvDefaultSuperuserEmail, defaultSuperuserEmail)
	if err != nil {
		return bootstrapIdentity{}, err
	}
	return bootstrapIdentity{nickname: nickname, email: email}, nil
}

// bootstrapRandom is the source of the generated password: crypto/rand,
// replaced only by tests.
var bootstrapRandom io.Reader = rand.Reader

// resolveBootstrapPassword returns the plain password and the variable it
// came from, or "" for a generated one (secrets.token_urlsafe(18)).
func resolveBootstrapPassword() (string, string, error) {
	for _, name := range []string{envAdminDefaultPassword, common.EnvDefaultSuperuserPassword} {
		if value := os.Getenv(name); value != "" {
			return value, name, nil
		}
	}
	raw := make([]byte, 18)
	if _, err := io.ReadFull(bootstrapRandom, raw); err != nil {
		return "", "", fmt.Errorf("generate bootstrap password: %w", err)
	}
	return base64.RawURLEncoding.EncodeToString(raw), "", nil
}

// bootstrapPasswordPath is <project base>/logs/admin_bootstrap_password.txt,
// the base being RAG_PROJECT_BASE, then RAG_DEPLOY_BASE, then the working
// directory the logger writes ./logs under.
func bootstrapPasswordPath() string {
	base := common.GetEnv(common.EnvRAGProjectBase)
	if base == "" {
		base = common.GetEnv(common.EnvRAGDeployBase)
	}
	if base == "" {
		base = utility.GetProjectBaseDirectory()
	}
	return filepath.Join(base, "logs", bootstrapPasswordFileName)
}

// writeBootstrapPasswordFile writes the generated password to its 0600 file
// and returns the path, or "" when it could not be written: the password is
// then unrecoverable, which beats leaking it into a log stream.
func writeBootstrapPasswordFile(password string) string {
	path := bootstrapPasswordPath()
	if err := replaceWithPrivateFile(path, password+"\n"); err != nil {
		logBootstrapError(fmt.Sprintf("Failed to write the admin bootstrap password file %s: %v", path, err))
		return ""
	}
	return path
}

// replaceWithPrivateFile writes content to a new 0600 file beside path and
// renames it over path. The rename replaces whatever path names, a symlink
// included, instead of writing through it, and the new file never takes an
// existing file's mode.
func replaceWithPrivateFile(path, content string) error {
	dir := filepath.Dir(path)
	_, statErr := os.Stat(dir)
	if err := os.MkdirAll(dir, 0o777); err != nil {
		return err
	}
	tmp := filepath.Join(dir, "."+filepath.Base(path)+"."+rand.Text()+".tmp")
	f, err := os.OpenFile(tmp, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0o600)
	if err != nil {
		return err
	}
	_, err = f.WriteString(content)
	if err == nil {
		err = f.Sync()
	}
	if closeErr := f.Close(); err == nil {
		err = closeErr
	}
	if err == nil {
		err = os.Rename(tmp, path)
	}
	if err != nil {
		_ = os.Remove(tmp)
		return err
	}
	// The rename survives a power loss once the directory is synced (and the
	// parent of a directory MkdirAll created). The file is in place either
	// way, so a file system that cannot sync a directory only gets a log line.
	syncs := []string{dir}
	if errors.Is(statErr, fs.ErrNotExist) {
		syncs = append(syncs, filepath.Dir(dir))
	}
	for _, d := range syncs {
		if err := syncBootstrapDir(d); err != nil {
			logBootstrapError(fmt.Sprintf("Failed to sync the directory %s of the admin bootstrap password file: %v", d, err))
		}
	}
	return nil
}

// syncBootstrapDir is syncDir; tests replace it.
var syncBootstrapDir = syncDir

// syncDir fsyncs a directory, so that a rename in it survives a power loss.
func syncDir(dir string) error {
	d, err := os.Open(dir)
	if err != nil {
		return err
	}
	err = d.Sync()
	if closeErr := d.Close(); err == nil {
		err = closeErr
	}
	return err
}

// Bootstrap runs the admin server's start-up account checks. The superuser
// identity is validated on every start, as the fork's admin server does at
// import; the default superuser is created or checked only when
// createDefaultAdmin is set, which the admin mode always does. Every error
// must stop the admin server.
func (s *Service) Bootstrap(createDefaultAdmin bool) error {
	identity, err := loadBootstrapIdentity()
	if err != nil {
		return err
	}
	if !createDefaultAdmin {
		return nil
	}
	return s.initDefaultAdmin(identity)
}

func (s *Service) initDefaultAdmin(identity bootstrapIdentity) error {
	var users []*entity.User
	if err := dao.DB.Where("is_superuser = ?", true).Find(&users).Error; err != nil {
		return fmt.Errorf("failed to query superusers: %w", err)
	}

	if len(users) == 0 {
		return s.createDefaultAdmin(identity)
	}

	active := false
	for _, user := range users {
		if user.IsActive == "1" {
			active = true
			break
		}
	}
	if !active {
		return errors.New("no active admin. Please update 'is_active' in db manually")
	}

	// An inactive row with the configured email is still the configured admin:
	// activity is enforced at login, so the bootstrap only repairs its tenant
	// and owner membership, whichever is missing.
	for _, user := range users {
		if user.Email != identity.email {
			continue
		}
		var added adminRowsAdded
		if err := dao.DB.Transaction(func(tx *gorm.DB) error {
			var err error
			added, err = addTenantForAdmin(tx, user.ID, user.Nickname, user.Email)
			return err
		}); err != nil {
			return err
		}
		added.log(user.ID, user.Email)
		return nil
	}

	emailSet := map[string]struct{}{}
	for _, user := range users {
		emailSet[user.Email] = struct{}{}
	}
	existing := make([]string, 0, len(emailSet))
	for email := range emailSet {
		existing = append(existing, email)
	}
	sort.Strings(existing)
	for i, email := range existing {
		existing[i] = pyvalue.StrRepr(email)
	}
	logBootstrapError(fmt.Sprintf("admin server: configured DEFAULT_SUPERUSER_EMAIL (%s) does not match any active superuser row; "+
		"existing admin emails: [%s]. Refusing to bootstrap to avoid diverging the credential from the env value.",
		pyvalue.StrRepr(identity.email), strings.Join(existing, ", ")))
	return fmt.Errorf("active superuser(s) exist but none match DEFAULT_SUPERUSER_EMAIL (%s). "+
		"Either unset the env var to keep the existing admin, or align the configured email with an existing admin row before restarting",
		pyvalue.StrRepr(identity.email))
}

func (s *Service) createDefaultAdmin(identity bootstrapIdentity) error {
	password, envName, err := resolveBootstrapPassword()
	if err != nil {
		return err
	}

	// Both login paths compare against base64(<plain password>).
	hashedPassword, err := common.GenerateWerkzeugPasswordHash(base64.StdEncoding.EncodeToString([]byte(password)))
	if err != nil {
		return fmt.Errorf("failed to hash password: %w", err)
	}

	userID := common.GenerateToken()
	accessToken := common.GenerateToken()
	status := "1"
	loginChannel := "password"
	isSuperuser := true
	user := &entity.User{
		ID:              userID,
		Email:           identity.email,
		Nickname:        identity.nickname,
		Password:        &hashedPassword,
		AccessToken:     &accessToken,
		Status:          &status,
		IsActive:        "1",
		IsAuthenticated: "1",
		IsAnonymous:     "0",
		LoginChannel:    &loginChannel,
		IsSuperuser:     &isSuperuser,
	}
	// The generated password is persisted before the account exists, so no
	// superuser can exist whose password nobody knows.
	path := ""
	if envName == "" {
		if path = writeBootstrapPasswordFile(password); path == "" {
			logBootstrapError(fmt.Sprintf("No superuser found and neither %s nor %s is set, "+
				"and the bootstrap password file could not be written. No superuser was created: "+
				"make the logs directory writable or set %s, then restart.",
				envAdminDefaultPassword, common.EnvDefaultSuperuserPassword, envAdminDefaultPassword))
			return errors.New("can't init admin: the bootstrap password file could not be written")
		}
	}

	// One transaction: a failed tenant step leaves no half-created superuser,
	// so the next start creates it anew (with a new password file).
	var added adminRowsAdded
	if err = dao.DB.Transaction(func(tx *gorm.DB) error {
		if err := tx.Create(user).Error; err != nil {
			return fmt.Errorf("can't init admin: %w", err)
		}
		var err error
		if added, err = addTenantForAdmin(tx, userID, identity.nickname, identity.email); err != nil {
			return fmt.Errorf("failed to add tenant for admin: %w", err)
		}
		return nil
	}); err != nil {
		return err
	}
	added.log(userID, identity.email)

	if envName != "" {
		common.Info(fmt.Sprintf("Created default superuser %s with the password from %s. Change it after the first login.",
			identity.email, envName))
		return nil
	}
	common.Warn(fmt.Sprintf("No superuser found and neither %s nor %s is set. "+
		"Created default superuser %s; its randomly generated password was written once to %s (mode 0600). "+
		"Read it there and change it immediately after the first login.",
		envAdminDefaultPassword, common.EnvDefaultSuperuserPassword, identity.email, path))
	return nil
}

func logBootstrapError(msg string) {
	if common.Logger != nil {
		common.Logger.Error(msg)
	}
}

// adminRowsAdded records which of the admin's rows addTenantForAdmin created,
// so they are logged only once the transaction committed.
type adminRowsAdded struct {
	tenant     bool
	membership bool
}

func (a adminRowsAdded) log(userID, email string) {
	if a.tenant {
		logTenantAdded(email)
	}
	if a.membership {
		common.Info(fmt.Sprintf("Added owner membership of tenant %s for email: %s", userID, email))
	}
}

// addTenantForAdmin creates, in tx, whichever of the admin's own tenant and
// owner membership is missing, so a start after a half-finished bootstrap
// repairs it. A membership of its own tenant under another role is not
// repaired (it may be deliberate); it is logged.
func addTenantForAdmin(tx *gorm.DB, userID, nickname, email string) (adminRowsAdded, error) {
	var added adminRowsAdded
	var tenant entity.Tenant
	err := tx.Where("id = ?", userID).Take(&tenant).Error
	switch {
	case errors.Is(err, gorm.ErrRecordNotFound):
		if err := createOwnerTenant(tx.Statement.Context, tx, userID, nickname); err != nil {
			return added, err
		}
		added.tenant = true
	case err != nil:
		return added, fmt.Errorf("failed to read the default admin's tenant: %w", err)
	}

	var memberships []entity.UserTenant
	if err := tx.Where("tenant_id = ? AND user_id = ?", userID, userID).Find(&memberships).Error; err != nil {
		return added, fmt.Errorf("failed to read the default admin's membership: %w", err)
	}
	if len(memberships) == 0 {
		status := "1"
		userTenant := withConfiguredDefaultModels(&entity.UserTenant{
			ID:        common.GenerateToken(),
			TenantID:  userID,
			UserID:    userID,
			InvitedBy: userID,
			Role:      "owner",
			Status:    &status,
		})
		if err := tx.Create(userTenant).Error; err != nil {
			return added, err
		}
		added.membership = true
		return added, nil
	}
	roleSet := map[string]struct{}{}
	for _, m := range memberships {
		if m.Role == "owner" {
			return added, nil
		}
		roleSet[m.Role] = struct{}{}
	}
	roles := make([]string, 0, len(roleSet))
	for role := range roleSet {
		roles = append(roles, role)
	}
	sort.Strings(roles)
	for i, role := range roles {
		roles[i] = pyvalue.StrRepr(role)
	}
	logBootstrapError(fmt.Sprintf("Admin %s has no 'owner' membership of its own tenant %s (found roles: [%s]); fix the user_tenant row manually.",
		email, userID, strings.Join(roles, ", ")))
	return added, nil
}

func logTenantAdded(email string) {
	common.Info(fmt.Sprintf("Added tenant for email: %s, A default tenant has been set; changing the default models after login is strongly recommended.", email))
}
