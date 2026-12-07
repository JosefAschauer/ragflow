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
// datasets (Gate F slice F-f, rebase invariants L18, L26, L31; P-RC267
// invariant 291). A change of a VISION_PARSER_CONFIG_KEYS key runs, in this
// order: every refusal of the update (a first pass that rolls back); the
// lab's refusal while a document of the dataset has an active ingestion
// task (V22-8); a try-acquire of the tenant index lock every index call
// holds; the same refusal again under the lock; the plan, which counts the
// dataset's vision points when a V7 input changes and decides none, a
// generation bump, in place or a refusal (_vision_change_decision); and one
// transaction that re-plans on the locked rows, moves the vision generation
// by compare-and-set on a bump, and stores the config, the vision record,
// the next settings generation and the propagation to unparsed documents.
// No vision store request writes.

// forkVisionStore is the part of the Qdrant vision store the plan reads and
// the converge reads and writes; *qdrant.Client implements it.
type forkVisionStore interface {
	CountVisionPoints(ctx context.Context, collection, datasetID string) (int, error)
	forkVisionConvergeStore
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
// value lets each document's own value decide: the enable flag, sparse mode
// and adaptive scope. vision_quantization is not one of them: it is in the
// vendored VISION_DATASET_DEFAULTED_KEYS (RC-357 D5), so the run's effective
// config mirrors the dataset's entry, and null or absent reads none
// everywhere (P-RC267 U8 Binding 5).
var visionRunKeys = []string{"enable_vision_rag", "vision_sparse_mode", "vision_adaptive_scope"}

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
	// settings is the record the merged config asks for
	// (forksettings.VisionAdmission); nil while vision is off.
	settings map[string]string
	// old and next are the V7 inputs of the stored and the merged config
	// (forksettings.VisionSchemaInputsOf).
	old, next forksettings.VisionSchemaInputs
	// schema: a V7 input changes and the change is not inert, so the plan
	// counts the dataset's vision points and decides.
	schema bool
}

func (c *forkVisionChange) equal(o *forkVisionChange) bool {
	return o != nil && slices.Equal(c.changed, o.changed) && (c.settings == nil) == (o.settings == nil) && maps.Equal(c.settings, o.settings) &&
		c.old.Equal(o.old) && c.next.Equal(o.next) && c.schema == o.schema
}

// decideForkVision returns the update's vision change (nil when no
// VISION_PARSER_CONFIG_KEYS key changes) or the lab's run-parity refusal: a
// change that leaves vision enabled with a setting the lab's vision run
// refuses by name (plan-mode vision_admission) is refused before it is
// stored, so the route never admits what the run then refuses. A null or
// absent dataset enable flag (the documents would decide vision) is refused
// by the coarse null rule before this judges anything. A stages value
// Python's int() cannot convert while vision is on (OverflowError) refuses.
func decideForkVision(stored, next map[string]any) (*forkVisionChange, *validate.RouteError) {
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
	old, err := forksettings.VisionSchemaInputsOf(stored)
	if err != nil {
		return nil, refuseVisionStages(err)
	}
	nextInputs, err := forksettings.VisionSchemaInputsOf(next)
	if err != nil {
		return nil, refuseVisionStages(err)
	}
	change := &forkVisionChange{changed: changed, settings: settings, old: old, next: nextInputs,
		schema: !old.Equal(nextInputs) && !forksettings.VisionChangeInert(old, nextInputs)}
	return change, nil
}

// refuseVisionStages answers the fork's uncaught OverflowError of
// vision_search_stages: the update fails with nothing saved.
func refuseVisionStages(err error) *validate.RouteError {
	return forkRefusal(common.CodeDataError, fmt.Sprintf("vision_search_stages cannot be read (%v); nothing was saved (lab refusal fork_vision_settings_stages)", err))
}

// forkVisionPending ends the first pass of an update that changes the
// dataset's vision settings: every refusal has answered and the pass rolled
// back.
type forkVisionPending struct {
	kbID, tenantID string
	change         *forkVisionChange
}

func (*forkVisionPending) Error() string { return "fork dataset update: vision-setting change pending" }

// forkVisionPlan is the decision planned under the tenant lock.
type forkVisionPlan struct {
	// read: the plan read the dataset's vision generation (generation) and
	// counted its points; the locked row must still be at generation.
	read       bool
	generation int32
	// bump: the save moves the dataset from generation to generation + 1.
	bump bool
	// record is the vision record the save stores (nil clears it); keep
	// leaves the stored record as it is.
	record map[string]string
	keep   bool
}

// forkVisionHeld is the second pass's warrant: the tenant lock is held and
// plan was decided for change.
type forkVisionHeld struct {
	change *forkVisionChange
	plan   *forkVisionPlan
}

// refuseActiveForkRuns is plan v2.3 V22-8 with the lab's active set: a
// document of the dataset whose latest ingestion task is CREATED,
// SCHEDULED, RUNNING or STOPPING (common.ActiveTaskStatuses, the set the
// fork PATCH's prior-parse refusal uses). Go's document progress is 0
// while a run is in flight (resetDocumentForRun), so the fork's
// progress > 0 skip cannot see a running document; this refusal is what
// keeps propagation off running documents.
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
// again under it, the plan, then the second pass under the lock. Every pass
// carries the update's embedding verdict; a pass before the plan that needs
// another check returns *forkEmbeddingPending to the caller, the pass after
// it answers it as a database failure. A pass that commits records its
// converge in save; the caller joins it after the lock is released.
func (d *DatasetService) updateForkDatasetVision(ctx context.Context, datasetID, tenantID string, req, ext map[string]any,
	pending *forkVisionPending, verdict *forkEmbeddingVerdict, save *forkSave) (map[string]interface{}, error) {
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
	// refusal answers on the state the plan reads, so only the gap between the
	// plan and the second pass remains, which that pass re-plans. Without a
	// vision change any more it is an ordinary update and commits.
	data, err := d.updateForkDatasetPass(held, datasetID, tenantID, req, ext, nil, verdict, save)
	var again *forkVisionPending
	if !errors.As(err, &again) {
		return data, err
	}
	pending = again
	plan, r := d.planForkVision(held, pending)
	if r != nil {
		return nil, r
	}
	data, err = d.updateForkDatasetPass(held, datasetID, tenantID, req, ext, &forkVisionHeld{change: pending.change, plan: plan}, verdict, save)
	if embedding := (*forkEmbeddingPending)(nil); errors.As(err, &embedding) {
		// The embedding pair changed after the plan: no second check runs
		// under the held lock.
		err = forkRefusal(common.CodeDataError, route.MessageDatabaseFailed)
	}
	return data, err
}

// forkVisionCountDeadline bounds the plan's two counts together (the fork's
// _VISION_STORE_DEADLINE_S). Tests shorten it.
var forkVisionCountDeadline = 10 * time.Second

// planForkVision decides the change under the tenant lock, where no index
// call can write the dataset's vision collections (P-RC267 U7 R3):
//   - no V7 input changes, or the change is inert (step 0): the record is
//     kept and nothing is read;
//   - otherwise the dataset's vision generation and record are read, the
//     current generation's collection is counted whole and the legacy
//     tenant-wide one by kb_id (countForkVisionPoints), and
//     forksettings.VisionChangeDecision decides: a refusal answers; a bump
//     clears the record (the next vision ingest records its snapshot), up to
//     the largest generation; in place keeps the record while vision is off
//     after the change, refuses an empty record (the run's
//     ErrVisionSettingsUnrecorded) or one naming another model (the full
//     id), and else records the change's settings.
func (d *DatasetService) planForkVision(ctx context.Context, pending *forkVisionPending) (*forkVisionPlan, *validate.RouteError) {
	store := forkVisionStoreOf(d.docEngine)
	if store == nil {
		return nil, forkRefusal(common.CodeDataError, "the document engine has no vision store for the vision write-time rules (lab refusal fork_vision_store)")
	}
	change := pending.change
	if !change.schema {
		return &forkVisionPlan{keep: true}, nil
	}
	kb, err := d.kbDAO.GetByID(ctx, dao.DB, pending.kbID)
	if err != nil || kb == nil {
		return nil, forkRefusal(common.CodeDataError, "Database operation failed")
	}
	record, err := dao.NewForkProfileDAO().GetVisionSettings(ctx, dao.DB, pending.kbID)
	if err != nil {
		return nil, forkRefusal(common.CodeDataError, "Database operation failed")
	}
	current, err := qdrant.VisionName(pending.tenantID, pending.kbID, int64(kb.VisionGeneration))
	if err != nil {
		return nil, forkRefusal(common.CodeDataError, fmt.Sprintf("vision collection names: %v (lab refusal fork_vision_store)", err))
	}
	currentPoints, legacyPoints, r := countForkVisionPoints(ctx, store, current, qdrant.LegacyVisionName(pending.tenantID), pending.kbID)
	if r != nil {
		return nil, r
	}
	plan := &forkVisionPlan{read: true, generation: kb.VisionGeneration}
	decision, message := forksettings.VisionChangeDecision(change.old, change.next, currentPoints, legacyPoints)
	switch {
	case decision == forksettings.VisionDecisionRefuse:
		return nil, forkRefusal(common.CodeDataError, message)
	case decision == forksettings.VisionDecisionBump:
		if int64(kb.VisionGeneration) >= qdrant.MaxVisionGeneration {
			return nil, forkRefusal(common.CodeDataError, fmt.Sprintf("the dataset's vision generation cannot advance past %d (lab refusal fork_vision_generation_limit)", qdrant.MaxVisionGeneration))
		}
		plan.bump = true
	case change.settings == nil:
		plan.keep = true
	case len(record) == 0:
		return nil, forkRefusal(common.CodeDataError, "the dataset's vision collection exists without recorded vision settings, which its vision runs refuse too; the settings cannot be reconciled (lab refusal fork_vision_settings_unrecorded)")
	case record["vision_retrieval_id"] != change.settings["vision_retrieval_id"]:
		return nil, forkRefusal(common.CodeDataError, fmt.Sprintf("the dataset's recorded vision settings name '%s' but its config names '%s', and its vision collection holds points (lab refusal fork_vision_settings_model)",
			record["vision_retrieval_id"], change.settings["vision_retrieval_id"]))
	default:
		plan.record = change.settings
	}
	return plan, nil
}

// countForkVisionPoints runs the plan's two counts concurrently under one
// deadline, as _vision_save_decision submits both to its executor: the
// current generation's collection whole, the legacy collection by kb_id. The
// first failure answers with the fork's texts; a count past the deadline is
// abandoned.
func countForkVisionPoints(ctx context.Context, store forkVisionStore, current, legacy, kbID string) (int, int, *validate.RouteError) {
	counting, cancel := context.WithTimeout(ctx, forkVisionCountDeadline)
	defer cancel()
	type count struct {
		n   int
		err error
	}
	currentOut, legacyOut := make(chan count, 1), make(chan count, 1)
	go func() {
		n, err := store.CountVisionPoints(counting, current, "")
		currentOut <- count{n, err}
	}()
	go func() {
		n, err := store.CountVisionPoints(counting, legacy, kbID)
		legacyOut <- count{n, err}
	}()
	var currentPoints, legacyPoints int
	for range 2 {
		var got count
		select {
		case got = <-currentOut:
			currentPoints = got.n
		case got = <-legacyOut:
			legacyPoints = got.n
		case <-counting.Done():
			got.err = counting.Err()
		}
		if got.err == nil {
			continue
		}
		if errors.Is(counting.Err(), context.DeadlineExceeded) && ctx.Err() == nil {
			return 0, 0, forkRefusal(common.CodeDataError, fmt.Sprintf("Vision settings were not applied: the dataset's vision collections could not be read within %g s. Retry.",
				forkVisionCountDeadline.Seconds()))
		}
		return 0, 0, forkRefusal(common.CodeDataError, fmt.Sprintf("Vision settings were not applied: the dataset's vision collections could not be read (%v).", got.err))
	}
	return currentPoints, legacyPoints, nil
}

// applyInTx is the second pass's vision part inside UpdateConfig's
// transaction (profile row held FOR UPDATE, knowledgebase row before it):
// the change re-planned on the locked config must be the one the plan
// decided, and a plan that read the vision generation needs the locked row
// still at it; a bump moves knowledgebase.vision_generation by
// compare-and-set; then the record and the next settings generation are
// stored and the changed keys propagate to the dataset's unparsed documents.
// Any failure refuses the whole update, the bump included: the
// compare-and-set runs only here, always with the settings generation's
// increment in the same transaction.
func (h *forkVisionHeld) applyInTx(ctx context.Context, tx *gorm.DB, kb *entity.Knowledgebase, stored, next map[string]any,
	change *forkVisionChange) *validate.RouteError {
	if !change.equal(h.change) || (h.plan.read && kb.VisionGeneration != h.plan.generation) {
		return forkRefusal(common.CodeDataError, refusalVisionConcurrent)
	}
	if h.plan.bump {
		moved, err := dao.NewKnowledgebaseDAO().BumpVisionGeneration(ctx, tx, kb.ID, h.plan.generation)
		if err != nil {
			return forkRefusal(common.CodeDataError, "Database operation failed")
		}
		if !moved {
			return forkRefusal(common.CodeDataError, refusalVisionConcurrent)
		}
	}
	profiles := dao.NewForkProfileDAO()
	state, err := profiles.ReadVisionState(ctx, tx, kb.ID)
	if err != nil {
		return forkRefusal(common.CodeDataError, "Database operation failed")
	}
	if !h.plan.keep {
		state.Record = h.plan.record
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
