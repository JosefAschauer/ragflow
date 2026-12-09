package forkquery

import (
	"context"
	"errors"
	"strings"

	"ragflow/internal/entity"
	"ragflow/internal/permission"

	"gorm.io/gorm"
)

// DatasetReadable answers whether userID may read the dataset kbID under the
// tag's checker (L29, WP17 U4). It binds userID itself, so the caller's user
// slot decides, whatever identity ctx carries.
//
// The row is read by the request id (the database collation applies) and the
// checker runs on the stored id: a differently spelled id of a readable dataset
// is readable here and answers the route's spelling refusal later.
//
// A blank kbID, a missing or disabled dataset and a denial answer false. An
// empty userID, a tenant without an active owner and a failed read are errors.
func DatasetReadable(ctx context.Context, db *gorm.DB, kbID, userID string) (bool, error) {
	if strings.TrimSpace(kbID) == "" {
		return false, nil
	}
	var stored []string
	if err := db.WithContext(ctx).Model(&entity.Knowledgebase{}).Where("id = ?", kbID).Limit(1).
		Pluck("id", &stored).Error; err != nil {
		return false, err
	}
	if len(stored) == 0 {
		return false, nil
	}
	ctx = permission.WithIdentity(ctx, userID, permission.TenantIDFromContext(ctx))
	err := permission.NewDatabaseChecker(db).CheckResource(ctx,
		permission.ResourceRef{Kind: permission.ResourceKindDataset, ID: stored[0]}, permission.OperationRead)
	switch {
	case err == nil:
		return true, nil
	case errors.Is(err, permission.ErrPermissionDenied), errors.Is(err, permission.ErrMembershipNotFound),
		errors.Is(err, permission.ErrResourceNotFound):
		return false, nil
	}
	return false, err
}
