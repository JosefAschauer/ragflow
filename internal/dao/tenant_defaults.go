package dao

import (
	"context"

	"ragflow/internal/entity"

	"gorm.io/gorm"
)

// TenantDefaultModels is a tenant's default models: its owner membership
// (GetOwnerByTenantID, the row migrateTenantDefaultModels moved the tenant's
// default-model columns into). A tenant without a joined owner row has no
// defaults: GetOwnerByTenantID answers an empty membership for it, as the
// fork reads a tenant whose default columns are NULL.
func TenantDefaultModels(ctx context.Context, db *gorm.DB, tenantID string) (*entity.UserTenant, error) {
	return NewUserTenantDAO().GetOwnerByTenantID(ctx, db, tenantID)
}

// TenantProviderByName is a tenant's model provider named name, as the fork
// reads it (one provider per tenant). Providers belong to a user since
// upstream #21740; the tenant's provider is its owner's, the rule of
// ModelFactory and the ingestion model dispatch; a tenant without an owner row
// reads user_id = tenant_id (GetOwnerByTenantID). The error is
// gorm.ErrRecordNotFound when there is no such provider.
func TenantProviderByName(ctx context.Context, db *gorm.DB, tenantID, name string) (*entity.TenantModelProvider, error) {
	owner, err := NewUserTenantDAO().GetOwnerByTenantID(ctx, db, tenantID)
	if err != nil {
		return nil, err
	}
	return NewTenantModelProviderDAO().GetByTenantIDAndUserIDAndProviderName(ctx, db, tenantID, owner.UserID, name)
}
