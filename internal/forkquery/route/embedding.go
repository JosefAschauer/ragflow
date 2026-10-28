package route

import (
	"context"
	"errors"

	"ragflow/internal/entity"
)

// Messages of verify_embedding_availability's own handlers (api_utils.py:694-699)
// and of the update route's except clause (dataset_api.py:320-325).
const (
	MessageDatabaseFailed = "Database operation failed"
	MessageInternalError  = "Internal server error"
)

// EmbeddingAvailability is verify_embedding_availability (api_utils.py:654-699)
// on the fork's resolver: resolve_model_config of the tenant's embedding ref.
// A LookupError answers its text; a store read error is the fork's
// OperationalError, "Database operation failed"; any other failure "Internal
// server error". A config the fork resolves but the lab's query worker cannot
// serve (RefuseModelConfig at a serving limit, RefuseLegacyModel) is available:
// availability does not serve the model.
func EmbeddingAvailability(ctx context.Context, store Store, catalog Catalog, tenantID, ref string) (bool, string) {
	r := &resolver{ctx: ctx, store: store, catalog: catalog}
	_, err := r.resolveModelConfig(tenantID, typeEmbedding, ref)
	return availability(err)
}

func availability(err error) (bool, string) {
	if err == nil {
		return true, ""
	}
	var exc *pyExc
	if errors.As(err, &exc) {
		if isLookupError(exc) {
			return false, exc.Str
		}
		return false, MessageInternalError
	}
	var lab *labError
	if errors.As(err, &lab) {
		if lab.refusal && !lab.decode && (lab.code == RefuseModelConfig || lab.code == RefuseLegacyModel) {
			return true, ""
		}
		return false, MessageInternalError
	}
	return false, MessageDatabaseFailed
}

// EmbeddingModelID is update_dataset's tenant_embd_id (dataset_api_service.py:
// 806-810): the ref itself when it is a tenant_model id, else resolve_model_id
// (tenant_model_service.py:681-705, without the TEI builtin branch, as the rest
// of this resolver). Its LookupError is a *pyExc; a store error is returned as is.
func EmbeddingModelID(ctx context.Context, store Store, tenantID, ref string) (string, error) {
	model, err := store.TenantModel(ctx, ref)
	if err != nil {
		return "", err
	}
	if model != nil {
		return ref, nil
	}
	pure, instanceName, providerName := splitModelName(ref)
	if providerName == "" {
		return "", lookupError("Provider name is required to resolve model id for " + ref + ".")
	}
	provider, err := store.ProviderByTenantAndName(ctx, tenantID, providerName)
	if err != nil {
		return "", err
	}
	if provider == nil {
		return "", lookupError("Provider " + providerName + " not found for model " + ref + ".")
	}
	r := &resolver{ctx: ctx, store: store}
	instance, err := r.instanceForModel(provider, instanceName, ref)
	if err != nil {
		return "", err
	}
	model, err = store.ModelByProviderInstanceTypeName(ctx, provider.ID, instance.ID, int(entity.ModelTypeEmbedding), pure)
	if err != nil {
		return "", err
	}
	if model == nil {
		return "", lookupError("Model " + ref + " not found for type " + typeEmbedding + ".")
	}
	return model.ID, nil
}

// EmbeddingModelIDFailure is the update route's answer to an EmbeddingModelID
// error: an OperationalError (a store read) "Database operation failed", any
// other exception "Internal server error" (dataset_api.py:320-325).
func EmbeddingModelIDFailure(err error) string {
	var exc *pyExc
	if errors.As(err, &exc) {
		return MessageInternalError
	}
	return MessageDatabaseFailed
}
