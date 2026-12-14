package forkrun

import (
	"context"
	"errors"
	"fmt"
	"sort"
	"strings"
	"time"

	"ragflow/internal/dao"
	"ragflow/internal/engine"
	"ragflow/internal/engine/qdrant"
	"ragflow/internal/engine/types"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode"
	"ragflow/internal/forkprofile"
	"ragflow/internal/storage"

	"gorm.io/gorm"
)

// VisionLifecycle is the vision-collection side of a fork document's
// lifecycle at the dataset's vision generation: reading image references,
// deleting points, mirroring document and chunk availability, and retiring a dataset
// (its legacy points, its collections of every generation).
// *qdrant.Client implements it.
type VisionLifecycle interface {
	VisionDocumentImageIDs(ctx context.Context, tenantID, datasetID string, generation int64, docID string) ([]string, error)
	DeleteVisionDocumentPoints(ctx context.Context, tenantID, datasetID string, generation int64, docID string) (int, error)
	SetVisionDocAvailability(ctx context.Context, tenantID, datasetID string, generation int64, docID string, available int) error
	SetVisionChunkAvailability(ctx context.Context, tenantID, datasetID string, generation int64, chunkIDs []string, available int) error
	DeleteLegacyDatasetPoints(ctx context.Context, tenantID, datasetID string) (int, error)
	ListCollections(ctx context.Context) ([]string, error)
	DropVisionCollection(ctx context.Context, tenantID, datasetID string, generation int64) error
}

var _ VisionLifecycle = (*qdrant.Client)(nil)

// EnginePurger removes a document's fork-run output. Its first change is the
// dataset's visual-graph token bump with the document's purge-open row,
// committed under the publication fence (VG design §10, §10.1 rows 1, 4, 6);
// then the steps of the fork's _purge_document_chunks
// (document_service.py:1587-1644): chunk and vision images, text rows, vision
// points, the derived-row owner detach under the dataset's detach mutex (the
// fork runs its detach first, :1597), document metadata, and last the
// run's ledger rows, the document's enrichment rows and decisions and its
// purge-open row, only after every other step succeeded. Each step is
// idempotent; a purge that failed after the bump keeps its purge-open row, so
// the sweep re-runs it.
//
// Vision is the engine's vision store (a Qdrant engine provides it), or Vision
// when set. An engine without one holds no vision points and the vision steps
// are skipped. An engine without DetachDocumentOwner holds no derived rows and
// the detach is skipped.
type EnginePurger struct {
	DB      *gorm.DB
	Engine  engine.DocEngine
	Objects storage.Storage
	Vision  VisionLifecycle
}

// visionLifecycle returns the vision store of p, or nil when there is none.
func (p EnginePurger) visionLifecycle() VisionLifecycle {
	if p.Vision != nil {
		return p.Vision
	}
	return engineVision(p.Engine)
}

// engineVision returns the engine's vision store, nil off fork mode.
func engineVision(docEngine engine.DocEngine) VisionLifecycle {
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

// PurgeDocument purges the document's output at the dataset's current vision
// generation, read once before any vision call, and at every generation its
// ledger and enrichment rows name (documentVisionGenerations). A bump between the read and
// the point delete leaves the read generation empty (a bump needs 0 points in
// the current generation), so nothing the purge should delete is lost. A
// dataset without its knowledgebase row fails the purge before any change.
func (p EnginePurger) PurgeDocument(ctx context.Context, tenantID, kbID, docID string) error {
	var generation int64
	if p.visionLifecycle() != nil {
		read, err := datasetVisionGeneration(ctx, p.DB, kbID)
		if err != nil {
			return err
		}
		generation = read
	}
	return p.purgeDocumentAt(ctx, tenantID, kbID, docID, generation)
}

// datasetVisionGeneration reads knowledgebase.vision_generation of the
// dataset; no row is an error.
func datasetVisionGeneration(ctx context.Context, db *gorm.DB, kbID string) (int64, error) {
	var values []int32
	if err := db.WithContext(ctx).Model(&entity.Knowledgebase{}).Where("id = ?", kbID).Limit(1).
		Pluck("vision_generation", &values).Error; err != nil {
		return 0, fmt.Errorf("vision generation of dataset %s: %w", kbID, err)
	}
	if len(values) == 0 {
		return 0, fmt.Errorf("vision generation of dataset %s: no knowledgebase row", kbID)
	}
	return int64(values[0]), nil
}

// documentVisionGenerations is current followed by every other distinct
// vision_generation of the document's ledger and enrichment rows, ascending
// (P-RC267 U9 C1): a run stamps its ledger with the generation it wrote its
// points in, and an enrichment row the generation of its verdict, so a purge
// at these generations reaches every point the document's runs wrote, also
// after a bump. These are the rows the purge deletes last; a failed read fails
// the purge before any change.
func documentVisionGenerations(ctx context.Context, db *gorm.DB, docID string, current int64) ([]int64, error) {
	var stamped []int32
	if err := db.WithContext(ctx).Model(&entity.Task{}).Where("doc_id = ? AND task_type IN ?", docID, []string{"", EnrichmentTaskType}).
		Distinct().Order("vision_generation").Pluck("vision_generation", &stamped).Error; err != nil {
		return nil, fmt.Errorf("vision generations of document %s: %w", docID, err)
	}
	generations := []int64{current}
	for _, value := range stamped {
		if at := int64(value); at != current {
			generations = append(generations, at)
		}
	}
	return generations, nil
}

// purgeDocumentAt is PurgeDocument with the vision calls at generation and at
// every generation the document's ledger and enrichment rows name.
func (p EnginePurger) purgeDocumentAt(ctx context.Context, tenantID, kbID, docID string, generation int64) error {
	index := "ragflow_" + tenantID
	objects := map[[2]string]bool{}
	var inventory []entity.ForkObjectInventory
	if err := p.DB.WithContext(ctx).Where("doc_id = ?", docID).Find(&inventory).Error; err != nil {
		return fmt.Errorf("read object inventory: %w", err)
	}
	for _, row := range inventory {
		objects[[2]string{row.Bucket, row.Key}] = true
	}
	exists, err := p.Engine.ChunkStoreExists(ctx, index, kbID)
	if err != nil {
		return fmt.Errorf("check text collection: %w", err)
	}
	if exists {
		refs, err := p.imageRefs(ctx, index, kbID, docID)
		if err != nil {
			return err
		}
		for _, ref := range refs {
			objects[ref] = true
		}
	}
	vision := p.visionLifecycle()
	var generations []int64
	if vision != nil {
		if generations, err = documentVisionGenerations(ctx, p.DB, docID, generation); err != nil {
			return err
		}
		// Read before the points go: the images are named only by their payloads.
		for _, at := range generations {
			names, err := vision.VisionDocumentImageIDs(ctx, tenantID, kbID, at, docID)
			if err != nil {
				return fmt.Errorf("read vision image references: %w", err)
			}
			for _, name := range names {
				if ref, ok := datasetObject(kbID, name); ok {
					objects[ref] = true
				}
			}
		}
	}
	owner := fmt.Sprintf("purge:%s:%d", docID, time.Now().UnixNano())
	if err := BumpPurgeTokenUnderFence(ctx, p.DB, kbID, docID, owner); err != nil {
		return err
	}
	for object := range objects {
		if err := p.Objects.Remove(ctx, object[0], object[1]); err != nil {
			return fmt.Errorf("remove object %s/%s: %w", object[0], object[1], err)
		}
	}
	if exists {
		if _, err := p.Engine.DeleteChunks(ctx, map[string]any{"doc_id": docID}, index, kbID); err != nil {
			return fmt.Errorf("delete text rows: %w", err)
		}
	}
	for _, at := range generations {
		if _, err := vision.DeleteVisionDocumentPoints(ctx, tenantID, kbID, at, docID); err != nil {
			return fmt.Errorf("delete vision points: %w", err)
		}
	}
	if detacher, ok := p.Engine.(ownerDetacher); ok && exists {
		if err := detachUnderMutex(ctx, detacher, index, kbID, docID, owner); err != nil {
			return err
		}
	}
	metadataExists, err := p.Engine.MetadataStoreExists(ctx, tenantID)
	if err != nil {
		return fmt.Errorf("check metadata store: %w", err)
	}
	if metadataExists {
		if _, err := p.Engine.DeleteMetadata(ctx, map[string]any{"id": docID}, tenantID); err != nil {
			return fmt.Errorf("delete document metadata: %w", err)
		}
	}
	// The ledger goes with the document's enrichment rows and decisions: they
	// describe output this purge removed. The widening only deletes; no reader
	// selects a document for purge by an enrichment row. The purge-open row
	// goes with them: every delete of this purge is done.
	return p.DB.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		if err := tx.Where("doc_id = ?", docID).Delete(&entity.ForkObjectInventory{}).Error; err != nil {
			return err
		}
		if err := tx.Where("doc_id = ?", docID).Delete(&entity.ForkEnrichmentDecision{}).Error; err != nil {
			return err
		}
		return tx.Where("doc_id = ? AND task_type IN ?", docID,
			[]string{"", EnrichmentTaskType, dao.VisualGraphPurgingTaskType}).Delete(&entity.Task{}).Error
	})
}

// BumpPurgeTokenUnderFence moves the dataset's visual-graph purge token and,
// for a document (docID not empty), writes its purge-open row, in one
// transaction committed under the publication fence (VG design §10 (1), §10.1
// rows 1, 4, 6). The caller counts itself bump-pending before it waits, so the
// gateway refuses new build mutations and the wait is at most one in-flight
// mutation; the fence is released and the count taken back as soon as the
// commit is done or the attempt failed. A failure here returns before any
// change; a failed take-back after the commit returns an error with the bump
// kept. Document purges and dataset delete (R2-5) use it.
func BumpPurgeTokenUnderFence(ctx context.Context, db *gorm.DB, kbID, docID, owner string) (err error) {
	if err := RaiseBumpPending(ctx, kbID); err != nil {
		return fmt.Errorf("visual graph purge fence of dataset %s: %w", kbID, err)
	}
	// Exactly one take-back per raise, also when ctx has ended.
	defer func() {
		if lowerErr := LowerBumpPending(context.WithoutCancel(ctx), kbID); lowerErr != nil {
			err = errors.Join(err, fmt.Errorf("visual graph purge fence of dataset %s: %w", kbID, lowerErr))
		}
	}()
	fence, err := VGFenceLocks(kbID, owner)
	if err != nil {
		return fmt.Errorf("visual graph purge fence of dataset %s: %w", kbID, err)
	}
	acquired, err := fence.AcquireWithin(ctx)
	if err != nil {
		return fmt.Errorf("visual graph purge fence of dataset %s: %w", kbID, err)
	}
	if !acquired {
		return fmt.Errorf("visual graph purge fence of dataset %s: %w", kbID, ErrLeaseUnavailable)
	}
	defer fence.Release(context.WithoutCancel(ctx))
	// A new transaction, opened after the fence is held and committed before
	// it is released (§10.1 row 4).
	return FencedTransaction(ctx, db, func(ctx context.Context, tx *gorm.DB) error {
		return dao.BumpPurgeToken(ctx, tx, kbID, docID)
	})
}

// VGFencedTxTimeout bounds one transaction run while the fence lock is held
// (a purge's token bump, the sweep's snapshot and publication): the lock's
// TTL (vgFenceTTL) is not renewed, and a purge's bump-pending count must not
// lapse during its fence wait plus its transaction (vgBumpPendingTTL). Tests
// shorten it.
var VGFencedTxTimeout = 30 * time.Second

// FencedTransaction runs fn in a new transaction under ctx bounded by
// VGFencedTxTimeout; fn gets the bounded context. A transaction still open at
// the bound is cancelled and rolled back.
func FencedTransaction(ctx context.Context, db *gorm.DB, fn func(ctx context.Context, tx *gorm.DB) error) error {
	ctx, cancel := context.WithTimeout(ctx, VGFencedTxTimeout)
	defer cancel()
	return db.WithContext(ctx).Transaction(func(tx *gorm.DB) error { return fn(ctx, tx) })
}

// ownerDetacher is the engine side of the derived-row owner detach;
// *qdrant.DocEngine implements it.
type ownerDetacher interface {
	DetachDocumentOwner(ctx context.Context, index, kbID, docID string) error
}

var _ ownerDetacher = (*qdrant.DocEngine)(nil)

// detachUnderMutex runs the document's owner detach, a read-modify-write of
// owner lists other documents' purges share, under the dataset's detach mutex
// (VG design §10 (2)). The mutex wait is bounded (VGDetachLocks) whatever
// deadline ctx has; a timeout fails the purge like any later step. Nothing
// else is taken while it is held.
func detachUnderMutex(ctx context.Context, detacher ownerDetacher, index, kbID, docID, owner string) error {
	lock, err := VGDetachLocks(kbID, owner)
	if err != nil {
		return fmt.Errorf("visual graph detach mutex of dataset %s: %w", kbID, err)
	}
	held, release, err := HoldLease(ctx, lock, RunLeaseTTL, RunLeaseRenew)
	if err != nil {
		return fmt.Errorf("visual graph detach mutex of dataset %s: %w", kbID, err)
	}
	defer release()
	if err := detacher.DetachDocumentOwner(held, index, kbID, docID); err != nil {
		return fmt.Errorf("detach derived-row owner: %w", err)
	}
	return nil
}

// datasetObject maps an image name to its object in the dataset's bucket.
func datasetObject(kbID, name string) ([2]string, bool) {
	key, ok := strings.CutPrefix(name, kbID+"-")
	return [2]string{kbID, key}, ok && key != ""
}

// imageRefs reads the document's img_id and display_img_id references. An
// image name is "<kb_id>-<key>" (the fork's image2id); only names in this
// dataset's bucket are taken, never split on another hyphen.
func (p EnginePurger) imageRefs(ctx context.Context, index, kbID, docID string) ([][2]string, error) {
	result, err := p.Engine.Search(ctx, &types.SearchRequest{IndexNames: []string{index}, KbIDs: []string{kbID},
		Filter: map[string]any{"doc_id": docID}, SelectFields: []string{"img_id", "display_img_id"},
		IncludeUnavailable: true, Limit: 1 << 30})
	if err != nil {
		return nil, fmt.Errorf("read image references: %w", err)
	}
	var refs [][2]string
	for _, chunk := range result.Chunks {
		for _, field := range []string{"img_id", "display_img_id"} {
			name, _ := chunk[field].(string)
			if ref, ok := datasetObject(kbID, name); ok {
				refs = append(refs, ref)
			}
		}
	}
	return refs, nil
}

// SetVisionDocAvailability mirrors a document's availability onto its vision
// points (update_vision_doc_availability, document_service.py:121-150) at the
// dataset's vision generation, when the dataset has a fork profile and the
// engine holds vision points. The profile and the generation are one read
// (dao.ForkProfileDAO.GetWithVisionGeneration). The text availability update
// comes first; a failure here is reported to the caller.
func SetVisionDocAvailability(ctx context.Context, docEngine engine.DocEngine, tenantID, kbID, docID string, available int) error {
	vision := engineVision(docEngine)
	if vision == nil || dao.DB == nil {
		return nil
	}
	profile, generation, err := dao.NewForkProfileDAO().GetWithVisionGeneration(ctx, dao.DB, kbID)
	if err != nil {
		return fmt.Errorf("fork profile of dataset %s: %w", kbID, err)
	}
	if profile == nil {
		return nil
	}
	return vision.SetVisionDocAvailability(ctx, tenantID, kbID, int64(generation), docID, available)
}

// SetVisionChunkAvailability mirrors a switch of chunks onto the vision points
// naming them (update_vision_regions_availability, document_service.py:224-262)
// at the dataset's vision generation, under the same gates as
// SetVisionDocAvailability: no store, no DB or no fork profile is no call.
func SetVisionChunkAvailability(ctx context.Context, docEngine engine.DocEngine, tenantID, kbID string, chunkIDs []string, available int) error {
	vision := engineVision(docEngine)
	if vision == nil || dao.DB == nil {
		return nil
	}
	profile, generation, err := dao.NewForkProfileDAO().GetWithVisionGeneration(ctx, dao.DB, kbID)
	if err != nil {
		return fmt.Errorf("fork profile of dataset %s: %w", kbID, err)
	}
	if profile == nil {
		return nil
	}
	return vision.SetVisionChunkAvailability(ctx, tenantID, kbID, int64(generation), chunkIDs, available)
}

// DeleteDatasetLegacyVision deletes a fork-profile dataset's points from the
// legacy tenant-wide vision collection (dataset_api_service.py:459-466), which
// is shared and never dropped. Call it under the dataset's guard, before the
// row transaction, while the profile row still exists; an error fails the
// delete.
func DeleteDatasetLegacyVision(ctx context.Context, docEngine engine.DocEngine, tenantID, kbID string) error {
	vision := engineVision(docEngine)
	if vision == nil {
		return nil
	}
	if forkProfile, err := hasForkProfile(ctx, kbID); err != nil || !forkProfile {
		return err
	}
	_, err := vision.DeleteLegacyDatasetPoints(ctx, tenantID, kbID)
	return err
}

// DropDatasetVisionCollections drops every vision collection the dataset owns
// (qdrant.OwnsVisionCollection: a per-dataset name of any generation with
// exactly this tenant and dataset), in sorted order, after the dataset's row
// transaction has committed. It is gated on the vision store alone: the
// profile row is gone by then, and a dataset that never had a profile owns no
// vision collection. It returns one message per failure (the listing, or a
// drop); a failed drop does not stop the others. Each failed collection stays
// orphaned: no later delete of the dataset sees it.
func DropDatasetVisionCollections(ctx context.Context, docEngine engine.DocEngine, tenantID, kbID string) []string {
	vision := engineVision(docEngine)
	if vision == nil {
		return nil
	}
	names, err := vision.ListCollections(ctx)
	if err != nil {
		return []string{fmt.Sprintf("Vision collections of dataset %s could not be listed (%v); they stay orphaned", kbID, err)}
	}
	var owned []string
	for _, name := range names {
		if qdrant.OwnsVisionCollection(tenantID, kbID, name) {
			owned = append(owned, name)
		}
	}
	sort.Strings(owned)
	var messages []string
	for _, name := range owned {
		err := dropOwnedVisionCollection(ctx, vision, tenantID, kbID, name)
		if err != nil {
			messages = append(messages, fmt.Sprintf("Vision collection %s of dataset %s was not dropped (%v); it stays orphaned", name, kbID, err))
		}
	}
	return messages
}

// dropOwnedVisionCollection drops one name OwnsVisionCollection admitted, by
// its parsed generation.
func dropOwnedVisionCollection(ctx context.Context, vision VisionLifecycle, tenantID, kbID, name string) error {
	parts, err := qdrant.ParseVisionName(name)
	if err != nil {
		return err
	}
	return vision.DropVisionCollection(ctx, tenantID, kbID, parts.Generation)
}

func hasForkProfile(ctx context.Context, kbID string) (bool, error) {
	if dao.DB == nil {
		return false, nil
	}
	profile, err := forkprofile.Of(ctx, dao.DB, kbID)
	if err != nil {
		return false, fmt.Errorf("fork profile of dataset %s: %w", kbID, err)
	}
	return profile != nil, nil
}

// Target is one fork-profile document whose output a guard purges.
type Target struct {
	TenantID string `gorm:"column:tenant_id"`
	KbID     string `gorm:"column:kb_id"`
	DocID    string `gorm:"column:doc_id"`
}

// Guard holds the run leases (rebase invariant L24) of the documents an
// upstream delete, rerun or rebuild is about to change. Taken before the
// caller changes anything and held until it has removed its own rows, it
// keeps a fork run from starting in between; while a run holds any of the
// leases the guard is refused, so the caller fails with nothing changed.
type Guard struct {
	ctx     context.Context
	purger  Purger
	targets []Target
	release func()
}

// GuardForkDocuments returns the guard for docIDs of a dataset: a no-op guard
// when the dataset has no fork profile, else one holding every document's run
// lease, purging with the configured engine and storage.
func GuardForkDocuments(ctx context.Context, tenantID, kbID string, docIDs ...string) (*Guard, error) {
	if dao.DB == nil || len(docIDs) == 0 {
		return &Guard{}, nil
	}
	profile, err := forkprofile.Of(ctx, dao.DB, kbID)
	if err != nil {
		return nil, fmt.Errorf("fork profile of dataset %s: %w", kbID, err)
	}
	if profile == nil {
		return &Guard{}, nil
	}
	targets := make([]Target, 0, len(docIDs))
	for _, docID := range docIDs {
		targets = append(targets, Target{TenantID: tenantID, KbID: kbID, DocID: docID})
	}
	if outer, ok := ctx.Value(guardKey{}).(*Guard); ok && outer.covers(docIDs) {
		// An enclosing operation already holds these leases (WithGuard): purge
		// under them; the enclosing guard releases them.
		return &Guard{ctx: outer.ctx, purger: outer.purger, targets: targets}, nil
	}
	// The leases come first, so a live run is what the caller reports.
	return holdConfiguredGuard(ctx, targets)
}

// Purgers returns the purger guards use: the configured engine and storage.
// Tests replace it.
var Purgers = func() (Purger, error) {
	docEngine := engine.Get()
	objects := storage.GetStorageFactory().GetStorage()
	if docEngine == nil || objects == nil {
		return nil, errors.New("fork documents: engine and storage are required")
	}
	return EnginePurger{DB: dao.DB, Engine: docEngine, Objects: objects}, nil
}

// holdConfiguredGuard takes the targets' leases, then the configured purger.
func holdConfiguredGuard(ctx context.Context, targets []Target) (*Guard, error) {
	guard, err := HoldGuard(ctx, nil, targets)
	if err != nil {
		return nil, err
	}
	if guard.purger, err = Purgers(); err != nil {
		guard.Release()
		return nil, err
	}
	return guard, nil
}

// HoldGuard takes the run lease of every target, or none: a lease another
// holder has makes it fail with ErrLeaseUnavailable after releasing the ones
// it took.
func HoldGuard(ctx context.Context, p Purger, targets []Target) (*Guard, error) {
	held, cancel := context.WithCancelCause(ctx)
	owner := fmt.Sprintf("guard:%d", time.Now().UnixNano())
	var releases []func()
	releaseAll := func() {
		for _, release := range releases {
			release()
		}
		cancel(nil)
	}
	seen := make(map[string]bool, len(targets))
	for _, target := range targets {
		if seen[target.DocID] {
			continue
		}
		seen[target.DocID] = true
		lease, release, err := HoldRunLease(held, target.DocID, owner)
		if err != nil {
			releaseAll()
			if errors.Is(err, ErrLeaseUnavailable) {
				return nil, fmt.Errorf("document %s is busy (a parse run or a purge holds it); stop any running parse and retry: %w", target.DocID, err)
			}
			return nil, err
		}
		releases = append(releases, release)
		// A lost lease ends the whole guard, so no purge runs unguarded.
		context.AfterFunc(lease, func() {
			if cause := context.Cause(lease); errors.Is(cause, errLeaseLost) {
				cancel(cause)
			}
		})
	}
	return &Guard{ctx: held, purger: p, targets: targets, release: releaseAll}, nil
}

type guardKey struct{}

// WithGuard returns ctx carrying g, so nested GuardForkDocuments calls for
// documents g already holds reuse its leases instead of being refused by them.
func WithGuard(ctx context.Context, g *Guard) context.Context {
	if g == nil || g.release == nil {
		return ctx
	}
	return context.WithValue(ctx, guardKey{}, g)
}

// Holds reports whether docID is one of the guard's targets: a fork-profile
// document whose lease the guard holds, itself or through the enclosing guard
// it was nested in (WithGuard). The no-op guard of a dataset without a fork
// profile holds nothing.
func (g *Guard) Holds(docID string) bool {
	for _, target := range g.targets {
		if target.DocID == docID {
			return true
		}
	}
	return false
}

func (g *Guard) covers(docIDs []string) bool {
	held := make(map[string]bool, len(g.targets))
	for _, target := range g.targets {
		held[target.DocID] = true
	}
	for _, docID := range docIDs {
		if !held[docID] {
			return false
		}
	}
	return g.release != nil
}

// GuardDocumentsByID holds the run leases of those docIDs that belong to
// fork-profile datasets, resolving each document's dataset and tenant. It
// guards upstream operations that remove a document's source before the
// document itself (file delete). Within each batch of ids the leases are taken
// in document id order, on every database. Off fork mode it is the no-op
// guard, with no read.
func GuardDocumentsByID(ctx context.Context, docIDs []string) (*Guard, error) {
	if dao.DB == nil || len(docIDs) == 0 || !forkmode.Enabled() {
		return &Guard{}, nil
	}
	var targets []Target
	for start := 0; start < len(docIDs); start += 1000 {
		var batch []Target
		err := dao.DB.WithContext(ctx).Raw(`SELECT d.id AS doc_id, d.kb_id AS kb_id, kb.tenant_id AS tenant_id
			FROM document d
			JOIN knowledgebase kb ON kb.id = d.kb_id
			JOIN fork_dataset_profile p ON p.kb_id = d.kb_id
			WHERE d.id IN ?
			ORDER BY d.id`, docIDs[start:min(start+1000, len(docIDs))]).Scan(&batch).Error
		if err != nil {
			return nil, fmt.Errorf("fork documents: %w", err)
		}
		targets = append(targets, batch...)
	}
	if len(targets) == 0 {
		return &Guard{}, nil
	}
	return holdConfiguredGuard(ctx, targets)
}

// Purge removes every target's fork output under the guard's leases.
func (g *Guard) Purge() error {
	for _, target := range g.targets {
		if err := g.purger.PurgeDocument(g.ctx, target.TenantID, target.KbID, target.DocID); err != nil {
			return fmt.Errorf("purge fork output of document %s: %w", target.DocID, err)
		}
	}
	return nil
}

// Context is the context the guard's work runs on: cancelled when a lease it
// holds is lost or it is released, so writes the caller makes under the
// guard after its purge stop with the lease. A guard that holds no lease (the
// no-op guard of a dataset without a fork profile) returns ctx.
func (g *Guard) Context(ctx context.Context) context.Context {
	if g == nil || g.ctx == nil {
		return ctx
	}
	return g.ctx
}

// Release gives the leases back; a no-op guard and a second call do nothing.
func (g *Guard) Release() {
	if g.release != nil {
		g.release()
		g.release = nil
	}
}
