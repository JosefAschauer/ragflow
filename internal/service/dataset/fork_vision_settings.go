package dataset

import (
	"context"
	"errors"
	"fmt"
	"maps"
	"slices"
	"strings"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/engine"
	"ragflow/internal/engine/kvrocks"
	"ragflow/internal/engine/qdrant"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode"
	"ragflow/internal/forkquery/route"
	"ragflow/internal/forksettings"
	"ragflow/internal/forksettings/validate"
	"ragflow/internal/ingestion/forkrun"

	"go.uber.org/zap"
	"gorm.io/gorm"
)

// The vision write-time rules of the fork's update_dataset on fork-profile
// datasets (Gate F slice F-f, plan v2 F5 with v2.1-v2.3; rebase invariants
// L18, L26, L31). A change of a VISION_PARSER_CONFIG_KEYS key runs, in this
// order: every refusal of the update (a first pass that rolls back); the
// lab's refusal while a document of the dataset has an active ingestion
// task (V22-8); a try-acquire of the tenant index lock every index call
// holds; the same refusal again under the lock; the store steps on the
// dataset's vision collections; and one transaction that re-plans on the
// locked rows and stores the config, the reconciled vision record, the next
// settings generation and the propagation to unparsed documents.

// forkVisionStore is the part of the Qdrant vision store the store steps
// use; *qdrant.Client implements it.
type forkVisionStore interface {
	CollectionExists(ctx context.Context, collection string) (bool, error)
	DeleteSparseVectorsByDataset(ctx context.Context, collection, datasetID string) (int, error)
	SetVisionQuantization(ctx context.Context, collection, mode string) error
	DropVisionCollection(ctx context.Context, tenantID, datasetID string, generation int64) error
	VisionCollectionState(ctx context.Context, collection string) (exists, hasGlobal bool, points int, err error)
}

var _ forkVisionStore = (*qdrant.Client)(nil)

// forkVisionStoreOf returns the document engine's vision store, nil when it
// has none or fork mode is off. Tests replace it.
var forkVisionStoreOf = func(docEngine engine.DocEngine) forkVisionStore {
	if !forkmode.Enabled() {
		return nil
	}
	if holder, ok := docEngine.(interface{ VisionStore() *qdrant.Client }); ok {
		if client := holder.VisionStore(); client != nil {
			return client
		}
	}
	return nil
}

// The settings route holds the tenant index lock with the index calls'
// lease timing (forkrun ProcessSidecar.LockTTL and LockRenewEvery).
const (
	forkSettingsLockTTL   = 5 * time.Minute
	forkSettingsLockRenew = time.Minute
)

// forkSettingsLock returns the tenant's index lock (forkrun.IndexLockKey of
// the tenant collection, the slotted lock every index call of the tenant
// holds a slot of) with the route's short wait; the route holds it exclusive.
// Without a Kvrocks client its locks answer kvrocks.ErrLockUnavailable. Tests
// replace it.
var forkSettingsLock = func(tenantID string) forkrun.SlotLock {
	return forkrun.SlotLock{Key: forkrun.IndexLockKey(forkrun.TenantCollection(tenantID)),
		Locks: func(key string, wait time.Duration) forkrun.Lock {
			return kvrocks.Get().NewLock(key, "", forkSettingsLockTTL, wait)
		},
		Wait: forkrun.SettingsLockWait, TTL: forkSettingsLockTTL, RenewEvery: forkSettingsLockRenew}
}

// The lab's named refusals of the vision write-time rules.
const (
	refusalVisionBusy        = "an index call of this tenant is running; retry the vision-setting change (lab refusal fork_vision_settings_busy)"
	refusalVisionRunning     = "a document of this dataset is being parsed (its ingestion task is active); stop it or wait before changing the vision settings (lab refusal fork_vision_settings_running)"
	refusalVisionConcurrent  = "the dataset's settings changed while this vision-setting change was being applied; retry (lab refusal fork_vision_settings_concurrent)"
	refusalVisionUnsupported = "the lab's vision runs refuse these settings (%s); the change is refused before it is stored (lab refusal fork_vision_settings_unsupported)"
	refusalVisionUnset       = "vision settings cannot change while %s is null or unset on the dataset: a document's own value would decide its runs; set these keys explicitly first, in this request or before it (lab refusal fork_vision_settings_null)"
)

// visionRunKeys are the dataset keys a vision run reads through
// effective_vision_config (canonical_plan.py) where a null or absent dataset
// value lets each document's own value decide: the enable flag,
// quantization, sparse mode and adaptive scope.
var visionRunKeys = []string{"enable_vision_rag", "vision_quantization", "vision_sparse_mode", "vision_adaptive_scope"}

// f13RewriteOnly is the change F13's rewrite of the stored reference's
// tenant model id makes on its own (every parser_config-bearing save of a
// vision dataset whose row lacks it).
var f13RewriteOnly = []string{"tenant_vision_retrieval_id"}

// isF13RewriteOnly reports a change that is F13's rewrite alone: the
// tenant model id is the only changed key and the merged config has vision
// on, so F13 ran and replaced any id the caller sent (review_f_f_fix3).
func isF13RewriteOnly(next map[string]any, changed []string) bool {
	return forkTruthy(next["enable_vision_rag"]) && slices.Equal(changed, f13RewriteOnly)
}

// unsetKey reports whether config's key is null or absent: the run's
// effective_vision_config then takes the document's own value.
func unsetKey(config map[string]any, key string) bool {
	value, ok := config[key]
	return !ok || value == nil
}

// refuseUnsetVisionKeys is the coarse fail-closed null rule (operator
// decision 2026-10-11, review_f_f_fix2): a vision-key change is refused,
// before any side effect, while any run-deciding key (visionRunKeys) is null
// or absent in the merged config, because a document's own value would then
// decide its runs and the route could neither apply nor record the change
// for it. The one exception is a change consisting only of F13's
// tenant_vision_retrieval_id rewrite, which changes no collection and no
// record.
func refuseUnsetVisionKeys(next map[string]any, changed []string) *validate.RouteError {
	if isF13RewriteOnly(next, changed) {
		return nil
	}
	var unset []string
	for _, key := range visionRunKeys {
		if unsetKey(next, key) {
			unset = append(unset, key)
		}
	}
	if len(unset) == 0 {
		return nil
	}
	return forkRefusal(common.CodeDataError, fmt.Sprintf(refusalVisionUnset, strings.Join(unset, ", ")))
}

// forkVisionChange is the vision part of one dataset update, decided on the
// merged config against the stored one.
type forkVisionChange struct {
	// changed are the VISION_PARSER_CONFIG_KEYS whose value changes (after
	// the F13 rewrite), sorted.
	changed []string
	// wipeSparse and quantization are the fork's store steps
	// (forksettings.PlanVisionStoreSteps).
	wipeSparse   bool
	quantization string
	// settings is the record the merged config asks for
	// (forksettings.VisionAdmission); nil while vision is off.
	settings map[string]string
	// rewriteOnly: the change is F13's tenant_vision_retrieval_id rewrite
	// alone; no store step runs and the record is kept.
	rewriteOnly bool
	// stagesRaised: vision stays or turns on and the effective search stages
	// go from below 3 to 3 (forksettings.VisionStagesRaised), so the
	// collection must be able to take the global vector (RC-247 D-1).
	stagesRaised bool
}

func (c *forkVisionChange) equal(o *forkVisionChange) bool {
	return o != nil && slices.Equal(c.changed, o.changed) && c.wipeSparse == o.wipeSparse &&
		c.quantization == o.quantization && (c.settings == nil) == (o.settings == nil) && maps.Equal(c.settings, o.settings) &&
		c.rewriteOnly == o.rewriteOnly && c.stagesRaised == o.stagesRaised
}

// decideForkVision returns the update's vision change (nil when no
// VISION_PARSER_CONFIG_KEYS key changes) or the lab's run-parity refusal: a
// change that leaves vision enabled with a setting the lab's vision run
// refuses by name (plan-mode vision_admission) is refused before it is
// stored, so the route never admits what the run then refuses. A null or
// absent dataset enable flag (the documents would decide vision) is refused
// by the coarse null rule before this judges anything.
func decideForkVision(stored, next map[string]any, steps *forksettings.VisionStorePlan) (*forkVisionChange, *validate.RouteError) {
	changed := forksettings.VisionKeysChanged(stored, next)
	if len(changed) == 0 {
		return nil, nil
	}
	if r := refuseUnsetVisionKeys(next, changed); r != nil {
		return nil, r
	}
	enabled, refused, settings := forksettings.VisionAdmission(next)
	if enabled && len(refused) > 0 {
		return nil, forkRefusal(common.CodeDataError, fmt.Sprintf(refusalVisionUnsupported, strings.Join(refused, ", ")))
	}
	raised, err := forksettings.VisionStagesRaised(stored, next)
	if err != nil {
		// The fork's int() raises OverflowError here and fails the update.
		return nil, forkRefusal(common.CodeDataError, fmt.Sprintf("vision_search_stages cannot be read (%v); nothing was saved (lab refusal fork_vision_settings_stages)", err))
	}
	change := &forkVisionChange{changed: changed, settings: settings, stagesRaised: raised}
	change.rewriteOnly = isF13RewriteOnly(next, changed)
	if steps != nil {
		change.wipeSparse, change.quantization = steps.WipeSparse, steps.Quantization
	}
	return change, nil
}

// forkVisionPending ends the first pass of an update that changes the
// dataset's vision settings: every refusal has answered and the pass rolled
// back.
type forkVisionPending struct {
	kbID, tenantID string
	change         *forkVisionChange
}

func (*forkVisionPending) Error() string { return "fork dataset update: vision-setting change pending" }

// forkVisionSteps are the store steps planned under the tenant lock and the
// vision record they leave.
type forkVisionSteps struct {
	// chunkZero is the dataset's chunk count read under the lock being 0.
	chunkZero bool
	// drop: the per-dataset vision collection is dropped.
	drop bool
	// wipe are the existing collections whose sparse vectors of the dataset
	// are cleared, in the fork's order (per-dataset, then legacy).
	wipe []string
	// quantize is the per-dataset collection's new quantization ("" none).
	quantize   string
	perDataset string
	// generation is the dataset's vision generation perDataset is named at.
	generation int64
	// record is the vision record after the steps (nil clears it); keep
	// leaves the stored record as it is.
	record map[string]string
	keep   bool
}

// forkVisionHeld is the second pass's warrant: the tenant lock is held, the
// steps for change ran.
type forkVisionHeld struct {
	change *forkVisionChange
	steps  *forkVisionSteps
}

// refuseActiveForkRuns is plan v2.3 V22-8 with the lab's active set: a
// document of the dataset whose latest ingestion task is CREATED,
// SCHEDULED, RUNNING or STOPPING (common.ActiveTaskStatuses, the set the
// fork PATCH's prior-parse refusal uses). Go's document progress is 0
// while a run is in flight (resetDocumentForRun), so the fork's
// progress > 0 skip cannot see a running document; this refusal is what
// keeps propagation and the empty-collection drop off running documents.
func refuseActiveForkRuns(ctx context.Context, kbID string) *validate.RouteError {
	active, err := dao.NewIngestionTaskDAO().CountActiveByDatasetID(ctx, dao.DB, kbID)
	if err != nil {
		return forkRefusal(common.CodeDataError, "Database operation failed")
	}
	if active > 0 {
		return forkRefusal(common.CodeDataError, refusalVisionRunning)
	}
	return nil
}

// updateForkDatasetVision applies a vision-setting change the first pass
// admitted: V22-8, the tenant index lock (try-acquire, named refusal), V22-8
// again under it, the store steps, then the second pass under the lock.
// Every pass carries the update's embedding verdict; a pass before the store
// steps that needs another check returns *forkEmbeddingPending to the
// caller, the pass after them answers it as a database failure.
func (d *DatasetService) updateForkDatasetVision(ctx context.Context, datasetID, tenantID string, req, ext map[string]any,
	pending *forkVisionPending, verdict *forkEmbeddingVerdict) (map[string]interface{}, error) {
	if r := refuseActiveForkRuns(ctx, pending.kbID); r != nil {
		return nil, r
	}
	held, release, err := forkSettingsLock(pending.tenantID).Exclusive(ctx)
	if errors.Is(err, forkrun.ErrLeaseUnavailable) {
		return nil, forkRefusal(common.CodeDataError, refusalVisionBusy)
	}
	if err != nil {
		return nil, forkRefusal(common.CodeDataError, fmt.Sprintf("the tenant index lock could not be taken: %v (lab refusal fork_vision_settings_lock)", err))
	}
	defer release()
	if r := refuseActiveForkRuns(held, pending.kbID); r != nil {
		return nil, r
	}
	// The first pass again under the lock (review_f_f finding 2): every
	// refusal answers on the state the steps will act on, so only the gap
	// between the steps and the second pass remains. Without a vision change
	// any more it is an ordinary update and commits.
	data, err := d.updateForkDatasetPass(held, datasetID, tenantID, req, ext, nil, verdict)
	var again *forkVisionPending
	if !errors.As(err, &again) {
		return data, err
	}
	pending = again
	steps, r := d.planForkVisionSteps(held, pending)
	if r != nil {
		return nil, r
	}
	if r := d.runForkVisionSteps(held, pending.tenantID, pending.kbID, steps); r != nil {
		return nil, r
	}
	data, err = d.updateForkDatasetPass(held, datasetID, tenantID, req, ext, &forkVisionHeld{change: pending.change, steps: steps}, verdict)
	if embedding := (*forkEmbeddingPending)(nil); errors.As(err, &embedding) {
		// The embedding pair changed after the steps ran: no second check runs
		// on top of applied steps.
		err = forkRefusal(common.CodeDataError, route.MessageDatabaseFailed)
	}
	var refusal *validate.RouteError
	if done := steps.ran(); done != "" && errors.As(err, &refusal) {
		return nil, &validate.RouteError{Status: refusal.Status, Code: refusal.Code,
			Message: refusal.Message + " (the vision store steps already ran: " + done + "; nothing else was saved, retry the change to complete it)"}
	}
	return data, err
}

// ran names the store steps that change the collections, "" when none.
func (s *forkVisionSteps) ran() string {
	var done []string
	if s.drop {
		done = append(done, "dropped "+s.perDataset)
	}
	if s.quantize != "" {
		done = append(done, "quantization "+s.quantize+" on "+s.perDataset)
	}
	for _, collection := range s.wipe {
		done = append(done, "sparse vectors cleared in "+collection)
	}
	return strings.Join(done, ", ")
}

// visionCollectionState is a strict read of the per-dataset vision
// collection (qdrant.Client.VisionCollectionState): points is the exact
// count of the whole collection.
type visionCollectionState struct {
	exists, hasGlobal bool
	points            int
}

// planForkVisionSteps decides the store steps under the tenant lock, where
// no index call can create or write the vision collection:
//   - chunk count 0 and an existing per-dataset collection whose record
//     differs from the settings the change asks for (or vision turned off),
//     holding no point at all: the collection is dropped (V22-8 and the
//     fence keep runs out) and the record cleared, so the next vision ingest
//     creates it with the new settings; with points it is treated as a
//     populated collection;
//   - a change that raises the effective search stages to 3 (RC-247 D-1)
//     over an existing collection without the global vector: dropped and
//     the record cleared when it holds no point, else refused; a collection
//     with the global vector, or none, takes the change;
//   - otherwise the fork's steps on what exists: the dataset's sparse
//     vectors cleared in the per-dataset and the legacy tenant-wide
//     collection when the sparse mode or model changed on a vision dataset,
//     the per-dataset collection's quantization set in place;
//   - an absent collection is done (plan v2.2), decided by CollectionExists
//     before each step (v2.3 V22-6);
//   - the record after the steps: cleared without a per-dataset collection;
//     kept when vision stays off over a collection (no run writes it then,
//     recorded or not); the change's settings when the collection stays and
//     vision is on (refused when the collection has no record, the run's
//     ErrVisionSettingsUnrecorded, or holds another model).
func (d *DatasetService) planForkVisionSteps(ctx context.Context, pending *forkVisionPending) (*forkVisionSteps, *validate.RouteError) {
	store := forkVisionStoreOf(d.docEngine)
	if store == nil {
		return nil, forkRefusal(common.CodeDataError, "the document engine has no vision store for the vision write-time rules (lab refusal fork_vision_store)")
	}
	kb, err := d.kbDAO.GetByID(ctx, dao.DB, pending.kbID)
	if err != nil || kb == nil {
		return nil, forkRefusal(common.CodeDataError, "Database operation failed")
	}
	record, err := dao.NewForkProfileDAO().GetVisionSettings(ctx, dao.DB, pending.kbID)
	if err != nil {
		return nil, forkRefusal(common.CodeDataError, "Database operation failed")
	}
	generation := int64(kb.VisionGeneration)
	perDataset, legacy, err := qdrant.VisionCollectionNames(pending.tenantID, pending.kbID, generation)
	if err != nil {
		return nil, forkRefusal(common.CodeDataError, fmt.Sprintf("vision collection names: %v (lab refusal fork_vision_store)", err))
	}
	exists := func(collection string) (bool, *validate.RouteError) {
		ok, err := store.CollectionExists(ctx, collection)
		if err != nil {
			return false, forkRefusal(common.CodeDataError, fmt.Sprintf("vision collection %s could not be checked: %v; nothing was saved (lab refusal fork_vision_store)", collection, err))
		}
		return ok, nil
	}
	change := pending.change
	steps := &forkVisionSteps{chunkZero: kb.ChunkNum == 0, perDataset: perDataset, generation: generation}
	if change.rewriteOnly {
		// F13's rewrite changes no collection and no record.
		steps.keep = true
		return steps, nil
	}
	want := change.settings
	present, r := exists(perDataset)
	if r != nil {
		return nil, r
	}
	// The per-dataset collection's state, read at most once per plan.
	var state *visionCollectionState
	readState := func() (*visionCollectionState, *validate.RouteError) {
		if state == nil {
			exists, hasGlobal, points, err := store.VisionCollectionState(ctx, perDataset)
			if err != nil {
				return nil, forkRefusal(common.CodeDataError, fmt.Sprintf("vision collection %s could not be read: %v; nothing was saved (lab refusal fork_vision_store)", perDataset, err))
			}
			state = &visionCollectionState{exists: exists, hasGlobal: hasGlobal, points: points}
		}
		return state, nil
	}
	if steps.chunkZero && present && (want == nil || !maps.Equal(record, want)) {
		// The chunk count is written best-effort after a run (review_f_f
		// finding 4): the collection must hold no point at all (an exact
		// count of the whole collection, as the fork's
		// drop_vision_idx_if_empty), or it is treated as populated.
		s, r := readState()
		if r != nil {
			return nil, r
		}
		if !s.exists || s.points == 0 {
			steps.drop, present = s.exists, false
		}
	}
	if change.stagesRaised && present {
		// RC-247 D-1: Qdrant cannot add the global vector to an existing
		// collection. With it the change goes on; an empty one is dropped so
		// the next ingest creates it with the vector; one with points refuses.
		s, r := readState()
		if r != nil {
			return nil, r
		}
		switch {
		case !s.exists:
			present = false
		case s.hasGlobal:
		case s.points == 0:
			steps.drop, present = true, false
		default:
			return nil, forkRefusal(common.CodeDataError, fmt.Sprintf("Vision search stages cannot change to 3: the dataset's vision collection %s was built "+
				"without the global vector and holds %d point(s), and Qdrant cannot add a vector to an "+
				"existing collection. Empty the collection first (delete the dataset's documents; points left without "+
				"a document need an operator cleanup), or create a new dataset with 3 stages.", perDataset, s.points))
		}
	}
	if change.wipeSparse {
		if present {
			steps.wipe = append(steps.wipe, perDataset)
		}
		legacyPresent, r := exists(legacy)
		if r != nil {
			return nil, r
		}
		if legacyPresent {
			steps.wipe = append(steps.wipe, legacy)
		}
	}
	if change.quantization != "" && present {
		steps.quantize = change.quantization
	}
	switch {
	case !present:
		steps.record = nil
	case change.settings == nil:
		steps.keep = true
	case len(record) == 0:
		return nil, forkRefusal(common.CodeDataError, "the dataset's vision collection exists without recorded vision settings, which its vision runs refuse too; the settings cannot be reconciled (lab refusal fork_vision_settings_unrecorded)")
	case modelName(record["vision_retrieval_id"]) != modelName(want["vision_retrieval_id"]):
		return nil, forkRefusal(common.CodeDataError, fmt.Sprintf("the dataset's vision collection holds vectors of '%s'; '%s' needs a dataset without chunks (lab refusal fork_vision_settings_model)",
			record["vision_retrieval_id"], want["vision_retrieval_id"]))
	default:
		steps.record = want
	}
	return steps, nil
}

// modelName is a vision reference without its instance and provider (the
// fork's _strip_provider).
func modelName(ref string) string {
	head, _, _ := strings.Cut(ref, "@")
	return head
}

// runForkVisionSteps runs the planned store steps in the fork's order
// (_apply_vision_store_changes, F-SET-16): the drop of an empty dataset's
// collection, then quantization in place, then the sparse wipes, the step
// that cannot be undone last, so a failing reversible step refuses the change
// before any vector is lost. Each step is idempotent, so a refused change is
// retried as a whole; a failure refuses it with the fork's message, which
// for a wipe names the sparse vectors already cleared.
func (d *DatasetService) runForkVisionSteps(ctx context.Context, tenantID, kbID string, steps *forkVisionSteps) *validate.RouteError {
	store := forkVisionStoreOf(d.docEngine)
	if steps.drop {
		if err := store.DropVisionCollection(ctx, tenantID, kbID, steps.generation); err != nil {
			return forkRefusal(common.CodeDataError, fmt.Sprintf("Vision settings were not applied: the dataset's vision collection %s could not be reset (%v).", steps.perDataset, err))
		}
	}
	if steps.quantize != "" {
		if err := store.SetVisionQuantization(ctx, steps.perDataset, steps.quantize); err != nil {
			return forkRefusal(common.CodeDataError, fmt.Sprintf("Vision quantization '%s' was not applied to %s (%v).", steps.quantize, steps.perDataset, err))
		}
	}
	cleared := 0
	for _, collection := range steps.wipe {
		n, err := store.DeleteSparseVectorsByDataset(ctx, collection, kbID)
		if err != nil {
			return forkRefusal(common.CodeDataError, fmt.Sprintf("Vision sparse settings were not applied: clearing the old sparse vectors in %s failed (%v); %d sparse vector(s) were already cleared, retry to finish.", collection, err, cleared))
		}
		cleared += n
		common.Info("fork dataset vision sparse settings changed: cleared sparse vectors", zap.String("kb_id", kbID),
			zap.String("collection", collection), zap.Int("cleared", n))
	}
	return nil
}

// applyInTx is the second pass's vision part inside UpdateConfig's
// transaction (profile row held FOR UPDATE, knowledgebase row before it):
// the change re-planned on the locked config must be the one the steps ran
// for (and the chunk count's zero-ness the same), then the record and the
// next settings generation are stored and the changed keys propagate to the
// dataset's unparsed documents. Any failure refuses the whole update.
func (h *forkVisionHeld) applyInTx(ctx context.Context, tx *gorm.DB, kb *entity.Knowledgebase, stored, next map[string]any,
	change *forkVisionChange) *validate.RouteError {
	if !change.equal(h.change) || (kb.ChunkNum == 0) != h.steps.chunkZero {
		return forkRefusal(common.CodeDataError, refusalVisionConcurrent)
	}
	profiles := dao.NewForkProfileDAO()
	state, err := profiles.ReadVisionState(ctx, tx, kb.ID)
	if err != nil {
		return forkRefusal(common.CodeDataError, "Database operation failed")
	}
	if !h.steps.keep {
		state.Record = h.steps.record
	}
	state.Generation++
	if err := profiles.WriteVisionState(ctx, tx, kb.ID, state); err != nil {
		return forkRefusal(common.CodeDataError, "Database operation failed")
	}
	if err := propagateForkVisionSettings(ctx, tx, kb.ID, next, stored); err != nil {
		return forkRefusal(common.CodeDataError, fmt.Sprintf("vision settings could not be propagated to the unparsed documents: %v; nothing was saved", err))
	}
	if err := markDatasetEnrichmentDue(ctx, tx, kb.ID, stored, next); err != nil {
		return forkRefusal(common.CodeDataError, fmt.Sprintf("the enrichment backfill could not be marked: %v; nothing was saved", err))
	}
	return nil
}

// markDatasetEnrichmentDue marks the enrichment of every document of the
// dataset due when the update changes an enrichment key (design S6 §2 W-b),
// inside the update's transaction. The marker pass clears the documents the
// change does not reach (a document-level override keeps the expected
// version, an unparsed document has no COMPLETED parse).
func markDatasetEnrichmentDue(ctx context.Context, tx *gorm.DB, kbID string, stored, next map[string]any) error {
	if !forksettings.EnrichmentKeysChanged(stored, next) {
		return nil
	}
	var ids []string
	if err := tx.WithContext(ctx).Model(&entity.Document{}).Where("kb_id = ?", kbID).Order("id").Pluck("id", &ids).Error; err != nil {
		return err
	}
	return forkrun.MarkEnrichmentDue(ctx, tx, ids)
}

// propagateForkVisionSettings ports
// _propagate_vision_settings_to_unparsed_documents
// (forksettings.PropagateVisionSettings) inside the update's transaction:
// the changed vision keys go to every document of the dataset with a fork
// row, no chunks and progress <= 0, through UpdateDocumentConfig (the
// document configs are locked after the profile row, L18; document rows are
// only read). Go's progress is 0 before and during a run, -1 after a failed
// or stopped one and 1 after a completed one, so with V22-8 (no active
// task) the fork's rule selects the same documents: never parsed, reset, or
// failed. Lab deviation: a failed listing or write fails the update (the
// fork logs it and keeps the saved config).
func propagateForkVisionSettings(ctx context.Context, tx *gorm.DB, kbID string, next, previous map[string]any) error {
	profiles := dao.NewForkProfileDAO()
	list := func() ([]forksettings.ListedDocument, error) {
		var rows []entity.Document
		if err := tx.WithContext(ctx).Select("id", "chunk_num", "progress").Where("kb_id = ?", kbID).
			Order("create_time DESC").Order("id DESC").Find(&rows).Error; err != nil {
			return nil, err
		}
		ids := make([]string, len(rows))
		for i, row := range rows {
			ids[i] = row.ID
		}
		configs, err := profiles.DocumentConfigs(ctx, tx, kbID, ids)
		if err != nil {
			return nil, err
		}
		listed := make([]forksettings.ListedDocument, 0, len(rows))
		for _, row := range rows {
			config, ok := configs[row.ID]
			if !ok {
				// No fork row: the document's runs read the dataset config.
				continue
			}
			listed = append(listed, forksettings.ListedDocument{ID: row.ID, ChunkNum: row.ChunkNum, Progress: row.Progress, ParserConfig: config})
		}
		return listed, nil
	}
	write := func(id string, changed map[string]any) error {
		_, err := profiles.UpdateDocumentConfig(ctx, tx, id, func(_ *gorm.DB, stored map[string]any) (map[string]any, bool, error) {
			if forkTruthy(changed["enable_vision_rag"]) && stored["enable_vision_rag"] == false {
				common.Warn("fork dataset vision settings: overriding a document-level enable_vision_rag=false on an unparsed document; re-apply the opt-out if it was deliberate",
					zap.String("kb_id", kbID), zap.String("doc_id", id))
			}
			return forksettings.ApplyConfigWrite(stored, forksettings.ConfigWrite{Config: changed})
		})
		return err
	}
	return forksettings.PropagateVisionSettings(next, previous, true, list, write)
}
