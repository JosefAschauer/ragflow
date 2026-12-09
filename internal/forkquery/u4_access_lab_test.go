package forkquery

import (
	"context"
	"errors"
	"strings"
	"testing"

	"ragflow/internal/entity"
	"ragflow/internal/permission"
)

// WP17 U4 pins of DatasetReadable (L29) and the delegation recheck on it.

// H-err: an empty user is an error, never a silent denial.
func TestU4DatasetReadableEmptyUserIsAnError(t *testing.T) {
	v := newEnv(t)
	ok, err := DatasetReadable(context.Background(), v.db, KB1, "")
	if ok || !errors.Is(err, permission.ErrUnauthenticated) {
		t.Fatalf("empty user: %v %v, want the unauthenticated error", ok, err)
	}
}

// C2: the recheck judges the delegation's user, whatever identity the
// request context carries: a still-readable member in the context does not
// keep a revoked delegation user's access.
func TestU4RecheckBindsTheDelegationUser(t *testing.T) {
	v := newEnv(t)
	other := strings.Repeat("e4", 16)
	valid := string(entity.StatusValid)
	if err := v.db.Create(&entity.UserTenant{ID: "ut-other-b", UserID: other, TenantID: TB, Role: "normal", InvitedBy: TB,
		Status: &valid}).Error; err != nil {
		t.Fatal(err)
	}
	token := v.register(TA, datasets(KB2), nil, false)
	ctx := permission.WithIdentity(context.Background(), other, TB)
	if err := v.reg.Recheck(ctx, token); err != nil {
		t.Fatalf("live delegation: %v", err)
	}
	if err := v.db.Model(&entity.UserTenant{}).Where("id = ?", "ut-a-b").Update("role", "invite").Error; err != nil {
		t.Fatal(err)
	}
	if err := v.reg.Recheck(ctx, token); err != ErrAccessRevoked {
		t.Fatalf("revoked delegation user, readable context user: %v, want ErrAccessRevoked", err)
	}
}
