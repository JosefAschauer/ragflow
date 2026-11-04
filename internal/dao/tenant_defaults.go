package dao

import (
	"context"
	"errors"

	"ragflow/internal/entity"

	"gorm.io/gorm"
)

// TenantDefaultModels is a tenant's default models: its owner membership
// (GetOwnerByTenantID, the row migrateTenantDefaultModels moved the tenant's
// default-model columns into). A tenant without a joined owner row has no
// defaults: the empty membership, as the fork reads a tenant whose default
// columns are NULL.
func TenantDefaultModels(ctx context.Context, db *gorm.DB, tenantID string) (*entity.UserTenant, error) {
	owner, err := NewUserTenantDAO().GetOwnerByTenantID(ctx, db, tenantID)
	if errors.Is(err, gorm.ErrRecordNotFound) {
		return &entity.UserTenant{TenantID: tenantID}, nil
	}
	if err != nil {
		return nil, err
	}
	return owner, nil
}
