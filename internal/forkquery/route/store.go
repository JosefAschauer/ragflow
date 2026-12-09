package route

import (
	"context"
	"errors"
	"sort"

	"ragflow/internal/dao"
	"ragflow/internal/entity"

	"gorm.io/gorm"
)

// Knowledgebase is a dataset row as the route and the worker read it: the
// knowledgebase columns plus the fork profile's parser_config (L18), which is
// the fork's kb.parser_config.
type Knowledgebase struct {
	ID           string
	TenantID     string
	Status       string
	EmbdID       string
	TenantEmbdID *string
	Permission   string
	Name         string
	Language     string
	Pagerank     int64
	// VisionGeneration is knowledgebase.vision_generation: the dataset's
	// current vision collection generation (the fork's kb.vision_generation).
	VisionGeneration int32
	// Profile reports a fork_dataset_profile row; ParserConfig is its stored
	// JSON text (empty when absent or NULL).
	Profile      bool
	ParserConfig string
}

// Store is every read the route makes, one method per fork service call it
// replaces. A lookup that finds nothing answers nil (or false) without an error;
// an error is a failed read. An error of type *pyExc is an exception the fork
// would raise at that site (tests inject the goldens' exceptions this way).
type Store interface {
	// Accessible is KnowledgebaseService.accessible (dao.KnowledgebaseDAO, L29).
	Accessible(ctx context.Context, kbID, userID string) (bool, error)
	// KnowledgebasesByIDs is KnowledgebaseService.get_by_ids: `WHERE id IN (...)`
	// without ORDER BY, one row per id, in primary-key order.
	KnowledgebasesByIDs(ctx context.Context, ids []string) ([]Knowledgebase, error)
	// KnowledgebaseByID is KnowledgebaseService.get_by_id.
	KnowledgebaseByID(ctx context.Context, id string) (*Knowledgebase, error)
	// DocumentIDsOfDatasets is KnowledgebaseService.list_documents_by_ids.
	DocumentIDsOfDatasets(ctx context.Context, kbIDs []string) ([]string, error)
	// DocumentsInDatasets returns the ids among docIDs whose row belongs to one
	// of kbIDs (the response scope check).
	DocumentsInDatasets(ctx context.Context, docIDs, kbIDs []string) (map[string]bool, error)

	TenantModel(ctx context.Context, id string) (*entity.TenantModel, error)
	TenantModelsByIDs(ctx context.Context, ids []string) ([]*entity.TenantModel, error)
	Provider(ctx context.Context, id string) (*entity.TenantModelProvider, error)
	ProvidersByIDs(ctx context.Context, ids []string) ([]*entity.TenantModelProvider, error)
	ProviderByTenantAndName(ctx context.Context, tenantID, name string) (*entity.TenantModelProvider, error)
	Instance(ctx context.Context, id string) (*entity.TenantModelInstance, error)
	InstancesByIDs(ctx context.Context, ids []string) ([]*entity.TenantModelInstance, error)
	InstanceByProviderAndName(ctx context.Context, providerID, name string) (*entity.TenantModelInstance, error)
	InstancesOfProvider(ctx context.Context, providerID string) ([]*entity.TenantModelInstance, error)
	// ModelByProviderInstanceTypeName is
	// TenantModelService.get_by_provider_id_and_instance_id_and_model_type_and_model_name.
	ModelByProviderInstanceTypeName(ctx context.Context, providerID, instanceID string, typeBit int, name string) (*entity.TenantModel, error)
	// LegacyModel is TenantLLMService.get_by_id(id) with the string the fork
	// passes: the database compares it with the integer key as it does for the fork.
	LegacyModel(ctx context.Context, id string) (*entity.TenantLLM, error)
	// LegacyModelsByName is TenantLLMService.query(tenant_id, llm_name, model_type[, llm_factory]).
	LegacyModelsByName(ctx context.Context, tenantID, llmName, modelType, factory string) ([]*entity.TenantLLM, error)
	// JoinedTenant is the fork's get_joined_tenants_by_user_id membership test (L29).
	JoinedTenant(ctx context.Context, userID, tenantID string) (bool, error)
}

// DBStore is the Store over the lab's MySQL.
type DBStore struct {
	DB *gorm.DB
}

var _ Store = DBStore{}

func absent[T any](row *T, err error) (*T, error) {
	if errors.Is(err, gorm.ErrRecordNotFound) {
		return nil, nil
	}
	return row, err
}

func (s DBStore) Accessible(ctx context.Context, kbID, userID string) (bool, error) {
	return dao.NewKnowledgebaseDAO().AccessibleE(ctx, s.DB, kbID, userID)
}

type kbScan struct {
	ID           string
	TenantID     string
	Status       *string
	EmbdID       string
	TenantEmbdID *string
	Permission   string
	Name         string
	Language     *string
	Pagerank     int64
	// VisionGeneration: the column is INT NOT NULL DEFAULT 0 (U1's migration).
	VisionGeneration int32
	ProfileKB        *string
	ParserConfig     *string
}

func (s DBStore) knowledgebases(ctx context.Context, ids []string) ([]Knowledgebase, error) {
	var rows []kbScan
	err := s.DB.WithContext(ctx).Table("knowledgebase AS k").
		Select("k.id, k.tenant_id, k.status, k.embd_id, k.tenant_embd_id, k.permission, k.name, k.language, k.pagerank, "+
			"k.vision_generation, p.kb_id AS profile_kb, p.parser_config").
		Joins("LEFT JOIN fork_dataset_profile p ON p.kb_id = k.id").
		Where("k.id IN ?", ids).Order("k.id").Scan(&rows).Error
	if err != nil {
		return nil, err
	}
	out := make([]Knowledgebase, 0, len(rows))
	for _, r := range rows {
		kb := Knowledgebase{ID: r.ID, TenantID: r.TenantID, EmbdID: r.EmbdID, TenantEmbdID: r.TenantEmbdID,
			Permission: r.Permission, Name: r.Name, Pagerank: r.Pagerank, VisionGeneration: r.VisionGeneration,
			Profile: r.ProfileKB != nil}
		if r.Status != nil {
			kb.Status = *r.Status
		}
		if r.Language != nil {
			kb.Language = *r.Language
		}
		if r.ParserConfig != nil {
			kb.ParserConfig = *r.ParserConfig
		}
		out = append(out, kb)
	}
	return out, nil
}

func (s DBStore) KnowledgebasesByIDs(ctx context.Context, ids []string) ([]Knowledgebase, error) {
	if len(ids) == 0 {
		return nil, nil
	}
	return s.knowledgebases(ctx, ids)
}

func (s DBStore) KnowledgebaseByID(ctx context.Context, id string) (*Knowledgebase, error) {
	rows, err := s.knowledgebases(ctx, []string{id})
	if err != nil || len(rows) == 0 {
		return nil, err
	}
	return &rows[0], nil
}

func (s DBStore) DocumentIDsOfDatasets(ctx context.Context, kbIDs []string) ([]string, error) {
	var ids []string
	err := s.DB.WithContext(ctx).Table("knowledgebase AS k").Select("d.id").
		Joins("JOIN document d ON d.kb_id = k.id").Where("k.id IN ?", kbIDs).Scan(&ids).Error
	return ids, err
}

func (s DBStore) DocumentsInDatasets(ctx context.Context, docIDs, kbIDs []string) (map[string]bool, error) {
	present := map[string]bool{}
	if len(docIDs) == 0 {
		return present, nil
	}
	var found []string
	err := s.DB.WithContext(ctx).Model(&entity.Document{}).Where("id IN ? AND kb_id IN ?", docIDs, kbIDs).
		Pluck("id", &found).Error
	for _, id := range found {
		present[id] = true
	}
	return present, err
}

func (s DBStore) TenantModel(ctx context.Context, id string) (*entity.TenantModel, error) {
	return absent(dao.NewTenantModelDAO().GetByID(ctx, s.DB, id))
}

func (s DBStore) TenantModelsByIDs(ctx context.Context, ids []string) ([]*entity.TenantModel, error) {
	return dao.NewTenantModelDAO().GetByIDs(ctx, s.DB, ids)
}

func (s DBStore) Provider(ctx context.Context, id string) (*entity.TenantModelProvider, error) {
	return absent(dao.NewTenantModelProviderDAO().GetByID(ctx, s.DB, id))
}

func (s DBStore) ProvidersByIDs(ctx context.Context, ids []string) ([]*entity.TenantModelProvider, error) {
	var rows []*entity.TenantModelProvider
	if len(ids) == 0 {
		return rows, nil
	}
	err := s.DB.WithContext(ctx).Where("id IN ?", ids).Find(&rows).Error
	return rows, err
}

// ProviderByTenantAndName is the tenant's provider by name (its owner's,
// dao.TenantProviderByName); nil when there is none.
func (s DBStore) ProviderByTenantAndName(ctx context.Context, tenantID, name string) (*entity.TenantModelProvider, error) {
	return absent(dao.TenantProviderByName(ctx, s.DB, tenantID, name))
}

func (s DBStore) Instance(ctx context.Context, id string) (*entity.TenantModelInstance, error) {
	return absent(dao.NewTenantModelInstanceDAO().GetByID(ctx, s.DB, id))
}

func (s DBStore) InstancesByIDs(ctx context.Context, ids []string) ([]*entity.TenantModelInstance, error) {
	var rows []*entity.TenantModelInstance
	if len(ids) == 0 {
		return rows, nil
	}
	err := s.DB.WithContext(ctx).Where("id IN ?", ids).Find(&rows).Error
	return rows, err
}

func (s DBStore) InstanceByProviderAndName(ctx context.Context, providerID, name string) (*entity.TenantModelInstance, error) {
	return absent(dao.NewTenantModelInstanceDAO().GetByProviderIDAndInstanceName(ctx, s.DB, providerID, name))
}

func (s DBStore) InstancesOfProvider(ctx context.Context, providerID string) ([]*entity.TenantModelInstance, error) {
	return dao.NewTenantModelInstanceDAO().GetAllInstancesByProviderID(ctx, s.DB, providerID)
}

func (s DBStore) ModelByProviderInstanceTypeName(ctx context.Context, providerID, instanceID string, typeBit int, name string) (*entity.TenantModel, error) {
	return absent(dao.NewTenantModelDAO().GetByProviderIDAndInstanceIDAndModelTypeAndModelName(ctx, s.DB, providerID, instanceID, typeBit, name))
}

func (s DBStore) LegacyModel(ctx context.Context, id string) (*entity.TenantLLM, error) {
	var row entity.TenantLLM
	return absent(&row, s.DB.WithContext(ctx).Where("id = ?", id).First(&row).Error)
}

func (s DBStore) LegacyModelsByName(ctx context.Context, tenantID, llmName, modelType, factory string) ([]*entity.TenantLLM, error) {
	var rows []*entity.TenantLLM
	q := s.DB.WithContext(ctx).Where("tenant_id = ? AND llm_name = ? AND model_type = ?", tenantID, llmName, modelType)
	if factory != "" {
		q = q.Where("llm_factory = ?", factory)
	}
	return rows, q.Find(&rows).Error
}

func (s DBStore) JoinedTenant(ctx context.Context, userID, tenantID string) (bool, error) {
	return dao.NewUserTenantDAO().IsJoinedTenant(ctx, s.DB, userID, tenantID)
}

var _ AuthStore = DBStore{}

// authScan is the user row _load_user reads; the queries carry the fork's
// status condition (upstream's user DAO filters no status) and no ORDER BY,
// as the fork's ORM query() does.
type authScan struct {
	ID          string
	AccessToken *string
}

func (s DBStore) authUsers(ctx context.Context, where string, arg string) (*AuthUser, error) {
	var rows []authScan
	err := s.DB.WithContext(ctx).Model(&entity.User{}).Select("id, access_token").
		Where(where+" AND status = ?", arg, string(entity.StatusValid)).Limit(1).Scan(&rows).Error
	if err != nil || len(rows) == 0 {
		return nil, err
	}
	user := &AuthUser{ID: rows[0].ID}
	if rows[0].AccessToken != nil {
		user.AccessToken = *rows[0].AccessToken
	}
	return user, nil
}

func (s DBStore) UserByAccessToken(ctx context.Context, accessToken string) (*AuthUser, error) {
	return s.authUsers(ctx, "access_token = ?", accessToken)
}

func (s DBStore) UserByID(ctx context.Context, id string) (*AuthUser, error) {
	return s.authUsers(ctx, "id = ?", id)
}

func (s DBStore) APITokenTenant(ctx context.Context, token string) (string, bool, error) {
	var tenants []string
	err := s.DB.WithContext(ctx).Model(&entity.APIToken{}).Where("token = ?", token).Limit(1).
		Pluck("tenant_id", &tenants).Error
	if err != nil || len(tenants) == 0 {
		return "", false, err
	}
	return tenants[0], true, nil
}

// distinctInOrder drops repeated values and keeps the first appearance order.
func distinctInOrder(values []string) []string {
	seen := map[string]bool{}
	out := []string{}
	for _, v := range values {
		if !seen[v] {
			seen[v] = true
			out = append(out, v)
		}
	}
	return out
}

// distinctSorted returns the distinct values in ascending order.
func distinctSorted(values []string) []string {
	out := distinctInOrder(values)
	sort.Strings(out)
	return out
}
