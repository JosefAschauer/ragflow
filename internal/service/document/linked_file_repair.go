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

package document

import (
	"bytes"
	"context"
	"errors"
	"fmt"
	"sort"
	"time"

	"gorm.io/gorm"
	"gorm.io/gorm/clause"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/storage"
)

// Linked-file repair states. A dataset file (a knowledgebase File row that is
// not a folder) should have one mapping, to the document it was created for,
// whose object is at (document.kb_id, document.location). The repair moves
// every other mapping of such a File to the document's own File row, copying
// an object where the document has none. It never removes or overwrites an
// object, with one exception: owner-gone, a LOCAL File of a deleted user that
// nothing maps any more (user delete keeps a File another user's document
// links; deleting that document leaves it ownerless). Its apply removes the
// object unless another File row names it, the row and, once no File row
// names the folder, the folder's empty bucket.
const (
	RepairSound               = "sound"
	RepairOwnerUndecided      = "owner-undecided"
	RepairColliding           = "colliding"
	RepairCollidingSourceLost = "colliding-source-lost"
	RepairAdopted             = "adopted"
	RepairAdoptedDiffers      = "adopted-differs"
	RepairAdoptedUnverified   = "adopted-unverified"
	RepairCopied              = "copied"
	RepairSourceLost          = "source-lost"
	RepairRowsOnly            = "rows-only"
	RepairMissingDocument     = "missing-document-mapping"
	RepairUnmappedFile        = "unmapped-file"
	// RepairOwnerGone is a LOCAL non-folder File with no mapping whose tenant
	// row and creator user row are both missing.
	RepairOwnerGone = "owner-gone"

	// RepairStale is the result of a planned write whose rows or destination
	// object changed after the snapshot; nothing is written for it.
	RepairStale = "stale"
)

// unmappedFileMinAge keeps a File the snapshot found without mappings out of
// the repair (unmapped-file and owner-gone) while it is young: an upload
// writes its File row before the mapping.
const unmappedFileMinAge = time.Hour

// LinkedFileRepairOptions selects the repair run.
type LinkedFileRepairOptions struct {
	// Apply writes the plan; without it the run only reports.
	Apply bool
	// Datasets limits the pairs to documents of these datasets. A scoped run
	// does not evaluate mappings whose document is missing or Files left
	// without mappings (unmapped-file, owner-gone): none names a dataset.
	Datasets []string
	// Now is the clock for the unmapped-file and owner-gone age; zero means
	// time.Now().
	Now time.Time
	// OnEntry, when set, receives each entry once it is decided (dry run) or
	// written (apply), in report order, so a report survives an interrupted
	// apply up to the last written entry.
	OnEntry func(LinkedFileRepairEntry)
}

// LinkedFileRepairEntry is one line of the report.
type LinkedFileRepairEntry struct {
	State           string `json:"state"`
	FileID          string `json:"file_id,omitempty"`
	MappingID       string `json:"mapping_id,omitempty"`
	DocumentID      string `json:"document_id,omitempty"`
	Dataset         string `json:"dataset,omitempty"`
	Key             string `json:"key,omitempty"`
	OwnerDocumentID string `json:"owner_document_id,omitempty"`
	OwnerDataset    string `json:"owner_dataset,omitempty"`
	SourceKey       string `json:"source_key,omitempty"`
	OwnerGone       bool   `json:"owner_gone,omitempty"`
	FileMissing     bool   `json:"file_missing,omitempty"`
	// Reparse marks a document whose chunks were not built from the object
	// it reads after the repair (colliding, copied).
	Reparse bool   `json:"reparse,omitempty"`
	NewKey  string `json:"new_key,omitempty"`
	NewFile string `json:"new_file_id,omitempty"`
	// Bucket is an owner-gone File's object bucket, its parent_id.
	Bucket string `json:"bucket,omitempty"`
	// Note records what an owner-gone apply found without failing: an
	// object already missing, a folder bucket that stayed.
	Note    string `json:"note,omitempty"`
	Applied bool   `json:"applied,omitempty"`
	// Result is empty when nothing was attempted or the write succeeded,
	// "stale" when the rows or the destination changed, else the error.
	Result string `json:"result,omitempty"`
}

// LinkedFileRepairReport is the plan of a run, and in apply mode its outcome.
type LinkedFileRepairReport struct {
	Entries []LinkedFileRepairEntry
	// Totals counts entries by state, and applied writes and stale results.
	Totals map[string]int
}

// repairSnapshot is everything the plan is decided from, read once.
type repairSnapshot struct {
	files    map[string]*entity.File // dataset files by id
	mappings []*entity.File2Document // of the dataset files, and those whose File is missing
	byFile   map[string][]*entity.File2Document
	docs     map[string]*entity.Document      // mapped documents that exist
	datasets map[string]*entity.Knowledgebase // every dataset
	folders  map[string]*entity.File          // parents of the dataset files
	// ownerless are the LOCAL non-folder Files with no mapping whose tenant
	// row and creator user row are both missing (owner-gone before the age).
	ownerless map[string]*entity.File
}

// pairFacts are the database and storage facts one pair's state needs.
type pairFacts struct {
	undecided  bool // the File's owner is not decided
	named      bool // another document of the pair's dataset names its key
	object     bool // an object exists at (dataset, key)
	source     bool // the owner's object exists
	bytesEqual bool // both objects exist and hold the same bytes
}

// classifyRepairPair decides the state of a pair that is not its File's
// owner pair. The order is the precedence of the states.
func classifyRepairPair(key string, f pairFacts) string {
	switch {
	case f.undecided:
		return RepairOwnerUndecided
	case key == "":
		return RepairRowsOnly
	case f.named && f.source:
		return RepairColliding
	case f.named:
		return RepairCollidingSourceLost
	case f.object && !f.source:
		return RepairAdoptedUnverified
	case f.object && f.bytesEqual:
		return RepairAdopted
	case f.object:
		return RepairAdoptedDiffers
	case f.source:
		return RepairCopied
	default:
		return RepairSourceLost
	}
}

// RepairLinkedFiles reports, and with Apply repairs, the dataset files whose
// mappings break the one-document-per-dataset-file rule (RC-146/147 legacy
// links). The plan is decided from one snapshot, so a dry run and an apply
// report the same plan; apply re-checks each pair's rows, and each copy's
// destination, right before writing. Apply is meant to run with the
// application stopped.
func (s *DocumentService) RepairLinkedFiles(ctx context.Context, opts LinkedFileRepairOptions) (*LinkedFileRepairReport, error) {
	store := storage.GetStorageFactory().GetStorage()
	if store == nil {
		return nil, errors.New("storage not initialized")
	}
	if opts.Apply {
		if err := refuseWhileTasksRun(ctx); err != nil {
			return nil, err
		}
	}
	snap, report, err := s.planLinkedFileRepair(ctx, store, opts)
	if err != nil {
		return nil, err
	}
	s.applyLinkedFileRepair(ctx, store, snap, report, opts)
	return report, nil
}

// refuseWhileTasksRun refuses an apply while any ingestion task is active or
// any task row is in progress (a visual-graph due marker aside): the repair's
// key checks and copies assume no writer runs beside it.
func refuseWhileTasksRun(ctx context.Context) error {
	db := dao.DB.WithContext(ctx)
	var active, inProgress int64
	if err := db.Model(&entity.IngestionTask{}).Where("status IN ?", common.ActiveTaskStatuses).Count(&active).Error; err != nil {
		return fmt.Errorf("count active ingestion tasks: %w", err)
	}
	if err := db.Model(&entity.Task{}).Where("progress >= 0 AND progress < 1 AND task_type <> ?", dao.VisualGraphDueTaskType).
		Count(&inProgress).Error; err != nil {
		return fmt.Errorf("count task rows in progress: %w", err)
	}
	if active > 0 || inProgress > 0 {
		return fmt.Errorf("apply refused: %d ingestion tasks active, %d task rows in progress; stop the API, ingestor and syncer and let the tasks finish first", active, inProgress)
	}
	return nil
}

// planLinkedFileRepair reads the snapshot and decides every entry's state.
func (s *DocumentService) planLinkedFileRepair(ctx context.Context, store storage.Storage, opts LinkedFileRepairOptions) (*repairSnapshot, *LinkedFileRepairReport, error) {
	now := opts.Now
	if now.IsZero() {
		now = time.Now()
	}
	snap, err := loadRepairSnapshot(ctx)
	if err != nil {
		return nil, nil, err
	}
	scope := map[string]bool{}
	for _, id := range opts.Datasets {
		scope[id] = true
	}
	inScope := func(kbID string) bool { return len(scope) == 0 || scope[kbID] }

	owners, undecided := decideRepairOwners(snap)
	report := &LinkedFileRepairReport{}
	// remaining counts each File's mappings left after this run's plan.
	remaining := map[string]int{}
	for fileID, mappings := range snap.byFile {
		remaining[fileID] = len(mappings)
	}
	var missing, pairs []LinkedFileRepairEntry
	for _, m := range snap.mappings {
		fileID, docID := deref(m.FileID), deref(m.DocumentID)
		file := snap.files[fileID]
		doc := snap.docs[docID]
		if doc == nil {
			if len(scope) == 0 {
				missing = append(missing, LinkedFileRepairEntry{State: RepairMissingDocument, FileID: fileID, MappingID: m.ID,
					DocumentID: docID, FileMissing: file == nil})
				remaining[fileID]--
			}
			continue
		}
		if !inScope(doc.KbID) {
			continue
		}
		entry := LinkedFileRepairEntry{FileID: fileID, MappingID: m.ID, DocumentID: docID, Dataset: doc.KbID, Key: deref(doc.Location),
			FileMissing: file == nil}
		owner := owners[fileID]
		if file != nil && owner != nil && owner.ID == doc.ID {
			entry.State = RepairSound
			pairs = append(pairs, entry)
			continue
		}
		facts := pairFacts{undecided: file != nil && undecided[fileID]}
		if owner != nil {
			entry.OwnerDocumentID, entry.OwnerDataset, entry.SourceKey = owner.ID, owner.KbID, deref(owner.Location)
		} else if !facts.undecided {
			entry.OwnerGone = true
		}
		if !facts.undecided && entry.Key != "" {
			if facts, err = s.repairPairFacts(ctx, store, doc, owner); err != nil {
				return nil, nil, fmt.Errorf("pair %s/%s: %w", fileID, docID, err)
			}
		}
		entry.State = classifyRepairPair(entry.Key, facts)
		entry.Reparse = entry.State == RepairColliding || entry.State == RepairCopied
		if movesMapping(entry.State) && file != nil {
			remaining[fileID]--
		}
		pairs = append(pairs, entry)
	}
	var unmapped []LinkedFileRepairEntry
	if len(scope) == 0 {
		for _, id := range sortedRepairKeys(snap.files) {
			file := snap.files[id]
			if remaining[id] > 0 {
				continue
			}
			// A File the snapshot found without mappings is left alone while
			// an upload may still be writing its mapping.
			if len(snap.byFile[id]) == 0 && (file.CreateTime == nil || now.Sub(time.UnixMilli(*file.CreateTime)) < unmappedFileMinAge) {
				continue
			}
			unmapped = append(unmapped, LinkedFileRepairEntry{State: RepairUnmappedFile, FileID: id, Key: deref(file.Location)})
		}
		for _, id := range sortedRepairKeys(snap.ownerless) {
			file := snap.ownerless[id]
			if file.CreateTime == nil || now.Sub(time.UnixMilli(*file.CreateTime)) < unmappedFileMinAge {
				continue
			}
			unmapped = append(unmapped, LinkedFileRepairEntry{State: RepairOwnerGone, FileID: id, Key: deref(file.Location), Bucket: file.ParentID})
		}
	}
	report.Entries = append(append(missing, pairs...), unmapped...)
	return snap, report, nil
}

// applyLinkedFileRepair walks the plan in report order (mappings without a
// document, then the pairs, then the Files left without mappings, then the
// owner-gone Files): with Apply
// it writes each entry, then hands it to OnEntry; the totals come last.
func (s *DocumentService) applyLinkedFileRepair(ctx context.Context, store storage.Storage, snap *repairSnapshot, report *LinkedFileRepairReport, opts LinkedFileRepairOptions) {
	now := opts.Now
	if now.IsZero() {
		now = time.Now()
	}
	for i := range report.Entries {
		if opts.Apply {
			s.applyRepairEntry(ctx, store, snap, &report.Entries[i], now)
		}
		if opts.OnEntry != nil {
			opts.OnEntry(report.Entries[i])
		}
	}
	report.count()
}

// count fills the totals: entries by state, applied writes, stale results and
// errors.
func (report *LinkedFileRepairReport) count() {
	report.Totals = map[string]int{}
	for _, e := range report.Entries {
		report.Totals[e.State]++
		if e.Applied {
			report.Totals["applied"]++
		}
		if e.Result == RepairStale {
			report.Totals[RepairStale]++
		} else if e.Result != "" {
			report.Totals["error"]++
		}
	}
}

// movesMapping reports whether the state's apply moves the pair's mapping to
// the document's own File row.
func movesMapping(state string) bool {
	switch state {
	case RepairColliding, RepairAdopted, RepairAdoptedDiffers, RepairAdoptedUnverified, RepairCopied, RepairRowsOnly:
		return true
	}
	return false
}

func loadRepairSnapshot(ctx context.Context) (*repairSnapshot, error) {
	db := dao.DB.WithContext(ctx)
	snap := &repairSnapshot{files: map[string]*entity.File{}, byFile: map[string][]*entity.File2Document{},
		docs: map[string]*entity.Document{}, datasets: map[string]*entity.Knowledgebase{}, folders: map[string]*entity.File{}}
	var files []*entity.File
	if err := db.Where("source_type = ? AND type <> ?", string(entity.FileSourceKnowledgebase), "folder").Find(&files).Error; err != nil {
		return nil, fmt.Errorf("load dataset files: %w", err)
	}
	fileIDs := make([]string, 0, len(files))
	parentIDs := map[string]bool{}
	for _, f := range files {
		snap.files[f.ID] = f
		fileIDs = append(fileIDs, f.ID)
		parentIDs[f.ParentID] = true
	}
	for start := 0; start < len(fileIDs); start += 500 {
		var batch []*entity.File2Document
		if err := db.Where("file_id IN ?", fileIDs[start:min(start+500, len(fileIDs))]).Find(&batch).Error; err != nil {
			return nil, fmt.Errorf("load mappings: %w", err)
		}
		snap.mappings = append(snap.mappings, batch...)
	}
	var dangling []*entity.File2Document
	if err := db.Table("file2document").Select("file2document.*").
		Joins("LEFT JOIN file ON file.id = file2document.file_id").Where("file.id IS NULL").Find(&dangling).Error; err != nil {
		return nil, fmt.Errorf("load mappings without a File: %w", err)
	}
	snap.mappings = append(snap.mappings, dangling...)
	sort.Slice(snap.mappings, func(i, j int) bool { return snap.mappings[i].ID < snap.mappings[j].ID })
	docIDs := map[string]bool{}
	for _, m := range snap.mappings {
		if fileID := deref(m.FileID); snap.files[fileID] != nil {
			snap.byFile[fileID] = append(snap.byFile[fileID], m)
		}
		if id := deref(m.DocumentID); id != "" {
			docIDs[id] = true
		}
	}
	ids := sortedRepairKeys(docIDs)
	for start := 0; start < len(ids); start += 500 {
		var batch []*entity.Document
		if err := db.Where("id IN ?", ids[start:min(start+500, len(ids))]).Find(&batch).Error; err != nil {
			return nil, fmt.Errorf("load documents: %w", err)
		}
		for _, d := range batch {
			snap.docs[d.ID] = d
		}
	}
	var datasets []*entity.Knowledgebase
	if err := db.Select("id", "tenant_id", "name", "create_time").Find(&datasets).Error; err != nil {
		return nil, fmt.Errorf("load datasets: %w", err)
	}
	for _, kb := range datasets {
		snap.datasets[kb.ID] = kb
	}
	parents := sortedRepairKeys(parentIDs)
	for start := 0; start < len(parents); start += 500 {
		var batch []*entity.File
		if err := db.Where("id IN ?", parents[start:min(start+500, len(parents))]).Find(&batch).Error; err != nil {
			return nil, fmt.Errorf("load folders: %w", err)
		}
		for _, f := range batch {
			snap.folders[f.ID] = f
		}
	}
	if err := loadOwnerlessFiles(db, snap); err != nil {
		return nil, err
	}
	return snap, nil
}

// localSourceTypes are the source types of a LOCAL File, whose object is at
// (parent_id, location).
var localSourceTypes = []string{string(entity.FileSourceLocal), "local"}

// loadOwnerlessFiles fills snap.ownerless: the LOCAL non-folder Files with no
// mapping, then those among them whose tenant row and creator user row are
// both missing.
func loadOwnerlessFiles(db *gorm.DB, snap *repairSnapshot) error {
	snap.ownerless = map[string]*entity.File{}
	var local []*entity.File
	if err := db.Table("file").Select("file.*").Joins("LEFT JOIN file2document ON file2document.file_id = file.id").
		Where("file2document.id IS NULL AND file.type <> ? AND file.source_type IN ?", "folder", localSourceTypes).
		Find(&local).Error; err != nil {
		return fmt.Errorf("load LOCAL files without mappings: %w", err)
	}
	tenantIDs, userIDs := map[string]bool{}, map[string]bool{}
	for _, f := range local {
		tenantIDs[f.TenantID] = true
		userIDs[f.CreatedBy] = true
	}
	liveTenants, err := existingIDs(db, &entity.Tenant{}, sortedRepairKeys(tenantIDs))
	if err != nil {
		return fmt.Errorf("load tenants of LOCAL files: %w", err)
	}
	liveUsers, err := existingIDs(db, &entity.User{}, sortedRepairKeys(userIDs))
	if err != nil {
		return fmt.Errorf("load creators of LOCAL files: %w", err)
	}
	for _, f := range local {
		if !liveTenants[f.TenantID] && !liveUsers[f.CreatedBy] {
			snap.ownerless[f.ID] = f
		}
	}
	return nil
}

// existingIDs returns which of ids have a row of model.
func existingIDs(db *gorm.DB, model any, ids []string) (map[string]bool, error) {
	found := map[string]bool{}
	for start := 0; start < len(ids); start += 500 {
		var batch []string
		if err := db.Model(model).Where("id IN ?", ids[start:min(start+500, len(ids))]).Pluck("id", &batch).Error; err != nil {
			return nil, err
		}
		for _, id := range batch {
			found[id] = true
		}
	}
	return found, nil
}

// decideRepairOwners returns each dataset file's owner: the one mapped
// document created no later than the File. Two such documents, or an owner
// outside the one dataset that the File's folder name and age point at,
// leave the owner undecided. No such document means the owner is gone.
func decideRepairOwners(snap *repairSnapshot) (map[string]*entity.Document, map[string]bool) {
	owners, undecided := map[string]*entity.Document{}, map[string]bool{}
	for fileID, file := range snap.files {
		// Without a create time the owner cannot be told from a link.
		if file.CreateTime == nil {
			undecided[fileID] = true
			continue
		}
		var candidates []*entity.Document
		for _, m := range snap.byFile[fileID] {
			doc := snap.docs[deref(m.DocumentID)]
			if doc != nil && doc.CreateTime != nil && *doc.CreateTime <= *file.CreateTime {
				candidates = append(candidates, doc)
			}
		}
		switch {
		case len(candidates) > 1:
			undecided[fileID] = true
		case len(candidates) == 1:
			if named := folderDataset(snap, file); named != "" && named != candidates[0].KbID {
				undecided[fileID] = true
				continue
			}
			owners[fileID] = candidates[0]
		}
	}
	return owners, undecided
}

// folderDataset returns the one dataset, created no later than the File, of
// the folder's tenant whose name is the File's folder name, or "".
func folderDataset(snap *repairSnapshot, file *entity.File) string {
	folder := snap.folders[file.ParentID]
	if folder == nil {
		return ""
	}
	match := ""
	for _, kb := range snap.datasets {
		if kb.Name != folder.Name || kb.TenantID != folder.TenantID || kb.CreateTime == nil || *kb.CreateTime > *file.CreateTime {
			continue
		}
		if match != "" {
			return ""
		}
		match = kb.ID
	}
	return match
}

// repairPairFacts reads the facts of a pair whose key is not empty.
func (s *DocumentService) repairPairFacts(ctx context.Context, store storage.Storage, doc, owner *entity.Document) (pairFacts, error) {
	var f pairFacts
	key := deref(doc.Location)
	var err error
	if f.named, err = s.documentDAO.LocationNamedInKB(ctx, dao.DB, doc.KbID, key, doc.ID); err != nil {
		return f, err
	}
	if f.object, err = store.ObjectExists(ctx, doc.KbID, key); err != nil {
		return f, err
	}
	if owner != nil && deref(owner.Location) != "" {
		if f.source, err = store.ObjectExists(ctx, owner.KbID, *owner.Location); err != nil {
			return f, err
		}
	}
	if f.object && f.source && !f.named {
		target, err := store.Get(ctx, doc.KbID, key)
		if err != nil {
			return f, err
		}
		source, err := store.Get(ctx, owner.KbID, *owner.Location)
		if err != nil {
			return f, err
		}
		f.bytesEqual = bytes.Equal(target, source)
	}
	return f, nil
}

// applyRepairEntry writes one planned entry and records its outcome; now is
// the run's clock for the owner-gone age.
func (s *DocumentService) applyRepairEntry(ctx context.Context, store storage.Storage, snap *repairSnapshot, e *LinkedFileRepairEntry, now time.Time) {
	var err error
	switch e.State {
	case RepairMissingDocument:
		err = dao.DB.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
			var docs int64
			if err := tx.Model(&entity.Document{}).Where("id = ?", e.DocumentID).Count(&docs).Error; err != nil {
				return err
			}
			if docs != 0 {
				return errRepairStale
			}
			return requireOne(tx.Where("id = ?", e.MappingID).Delete(&entity.File2Document{}))
		})
	case RepairUnmappedFile:
		err = dao.DB.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
			var mappings int64
			if err := tx.Model(&entity.File2Document{}).Where("file_id = ?", e.FileID).Count(&mappings).Error; err != nil {
				return err
			}
			if mappings != 0 {
				return errRepairStale
			}
			return requireOne(tx.Unscoped().Where("id = ? AND source_type = ? AND type <> ?", e.FileID,
				string(entity.FileSourceKnowledgebase), "folder").Delete(&entity.File{}))
		})
	case RepairOwnerGone:
		err = releaseOwnerGone(ctx, store, e, now)
	case RepairAdopted, RepairAdoptedDiffers, RepairAdoptedUnverified, RepairRowsOnly:
		err = s.moveToOwnFileRow(ctx, snap, e, "")
	case RepairCopied:
		err = s.copyThenMove(ctx, store, snap, e, e.Key)
	case RepairColliding:
		err = s.copyThenMove(ctx, store, snap, e, "")
	default:
		return
	}
	switch {
	case errors.Is(err, errRepairStale):
		e.Result = RepairStale
	case err != nil:
		e.Result = err.Error()
	default:
		e.Applied = true
	}
}

var errRepairStale = errors.New(RepairStale)

// ownerGoneFile re-reads an owner-gone entry's predicate: the File row is
// LOCAL, not a folder, at the planned (bucket, key), without mappings, and its
// tenant row and creator user row are both missing, and it is at least
// unmappedFileMinAge old at now. Otherwise the entry is stale.
func ownerGoneFile(db *gorm.DB, e *LinkedFileRepairEntry, now time.Time) (*entity.File, error) {
	var file entity.File
	if err := db.Where("id = ? AND type <> ? AND source_type IN ?", e.FileID, "folder", localSourceTypes).Take(&file).Error; err != nil {
		if dao.IsNotFoundErr(err) {
			return nil, errRepairStale
		}
		return nil, err
	}
	if file.ParentID != e.Bucket || deref(file.Location) != e.Key {
		return nil, errRepairStale
	}
	if file.CreateTime == nil || now.Sub(time.UnixMilli(*file.CreateTime)) < unmappedFileMinAge {
		return nil, errRepairStale
	}
	for _, check := range []struct {
		model     any
		condition string
		arg       string
	}{
		{&entity.File2Document{}, "file_id = ?", file.ID},
		{&entity.Tenant{}, "id = ?", file.TenantID},
		{&entity.User{}, "id = ?", file.CreatedBy},
	} {
		var n int64
		if err := db.Model(check.model).Where(check.condition, check.arg).Count(&n).Error; err != nil {
			return nil, err
		}
		if n != 0 {
			return nil, errRepairStale
		}
	}
	return &file, nil
}

// releaseOwnerGone removes an owner-gone File: its row first, then its object
// through dao.ReleaseFileObject, which keeps it while another File or a commit
// item names it (a kept, missing or retained object is noted), and, when no
// File row names its folder any more, the folder's bucket if it is empty (a
// refusal is noted). The row delete re-reads the predicate first.
func releaseOwnerGone(ctx context.Context, store storage.Storage, e *LinkedFileRepairEntry, now time.Time) error {
	db := dao.DB.WithContext(ctx)
	if _, err := ownerGoneFile(db, e, now); err != nil {
		return err
	}
	var deleted *entity.File
	if err := db.Transaction(func(tx *gorm.DB) error {
		var err error
		deleted, err = deleteOwnerGoneRow(tx, e, now)
		return err
	}); err != nil {
		return err
	}
	// The pair the deleted row named, read on the locked row.
	bucket, key := deleted.ParentID, deref(deleted.Location)
	if key == "" {
		e.Note = "no object key"
	} else {
		outcome, namer, err := dao.ReleaseFileObject(ctx, dao.DB, store, bucket, key)
		switch {
		case err != nil:
			// The row is gone; the object stays as an unnamed object.
			e.Note = "object retained: release failed: " + err.Error()
		case outcome == dao.FileObjectKept && namer.Table == "file":
			e.Note = "object shared with file " + namer.ID + "; kept"
		case outcome == dao.FileObjectKept:
			e.Note = "object named by commit item " + namer.ID + "; kept"
		case outcome == dao.FileObjectMissing:
			e.Note = "object already missing"
		}
	}
	// The folder row went with its user; a File row still under the folder
	// keeps the bucket.
	var named int64
	err := db.Model(&entity.File{}).Where("id = ? OR parent_id = ?", e.Bucket, e.Bucket).Count(&named).Error
	if err == nil && named == 0 {
		err = store.RemoveEmptyBucket(ctx, e.Bucket)
	}
	if err != nil {
		if e.Note != "" {
			e.Note += "; "
		}
		e.Note += "folder bucket kept: " + err.Error()
	}
	return nil
}

// deleteOwnerGoneRow deletes an owner-gone File row in tx and returns the row
// it deleted, whose (parent_id, location) the caller releases. The row is
// locked FOR UPDATE as the transaction's first statement, so the predicate is
// re-checked on the latest committed row (the first plain read comes after
// the lock) and no move can re-point it before the delete.
func deleteOwnerGoneRow(tx *gorm.DB, e *LinkedFileRepairEntry, now time.Time) (*entity.File, error) {
	var locked []entity.File
	if err := tx.Clauses(clause.Locking{Strength: "UPDATE"}).Select("id").Where("id = ?", e.FileID).Find(&locked).Error; err != nil {
		return nil, err
	}
	if len(locked) == 0 {
		return nil, errRepairStale
	}
	file, err := ownerGoneFile(tx, e, now)
	if err != nil {
		return nil, err
	}
	if err := requireOne(tx.Where("id = ?", e.FileID).Delete(&entity.File{})); err != nil {
		return nil, err
	}
	return file, nil
}

func requireOne(result *gorm.DB) error {
	if result.Error != nil {
		return result.Error
	}
	if result.RowsAffected != 1 {
		return errRepairStale
	}
	return nil
}

// copyThenMove copies the owner's object into the pair's dataset, at key or,
// when key is empty, at a fresh key no object or document there uses, then
// moves the mapping. The destination is checked right before the copy; an
// object there makes the pair stale.
func (s *DocumentService) copyThenMove(ctx context.Context, store storage.Storage, snap *repairSnapshot, e *LinkedFileRepairEntry, key string) error {
	if key == "" {
		name := e.Key
		if doc := snap.docs[e.DocumentID]; doc != nil && deref(doc.Name) != "" {
			name = *doc.Name
		}
		for attempt := 0; ; attempt++ {
			candidate := storageObjectPath("", name, attempt)
			exists, err := store.ObjectExists(ctx, e.Dataset, candidate)
			if err != nil {
				return err
			}
			if exists {
				continue
			}
			named, err := s.documentDAO.LocationNamedInKB(ctx, dao.DB, e.Dataset, candidate)
			if err != nil {
				return err
			}
			if !named {
				key = candidate
				break
			}
		}
	}
	exists, err := store.ObjectExists(ctx, e.Dataset, key)
	if err != nil {
		return err
	}
	if exists {
		return errRepairStale
	}
	if !store.Copy(ctx, e.OwnerDataset, e.SourceKey, e.Dataset, key) {
		return fmt.Errorf("copy %s/%s to %s/%s failed", e.OwnerDataset, e.SourceKey, e.Dataset, key)
	}
	if key != e.Key {
		e.NewKey = key
	}
	return s.moveToOwnFileRow(ctx, snap, e, e.NewKey)
}

// moveToOwnFileRow gives the pair's document its own File row in its
// dataset's folder and moves the pair's mapping onto it; with newKey it also
// points the document at that key. The pair's rows must be as the snapshot
// read them.
func (s *DocumentService) moveToOwnFileRow(ctx context.Context, snap *repairSnapshot, e *LinkedFileRepairEntry, newKey string) error {
	kb, err := s.kbDAO.GetByID(ctx, dao.DB, e.Dataset)
	if err != nil {
		return fmt.Errorf("dataset %s: %w", e.Dataset, err)
	}
	// There is no acting user: the folder is the dataset tenant's.
	folder, err := s.ensureKBFolder(ctx, kb, kb.TenantID)
	if err != nil {
		return err
	}
	doc := *snap.docs[e.DocumentID]
	if newKey != "" {
		doc.Location = &newKey
	}
	file := dao.DatasetDocumentFile(common.GenerateToken(), &doc, folder.ID, kb.TenantID)
	err = dao.DB.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		var current entity.Document
		if err := tx.Where("id = ?", e.DocumentID).Take(&current).Error; err != nil {
			if dao.IsNotFoundErr(err) {
				return errRepairStale
			}
			return err
		}
		if deref(current.Location) != e.Key || current.KbID != e.Dataset {
			return errRepairStale
		}
		if newKey != "" {
			if err := requireOne(tx.Model(&entity.Document{}).Where("id = ? AND location = ?", e.DocumentID, e.Key).
				Update("location", newKey)); err != nil {
				return err
			}
		}
		if err := tx.Create(file).Error; err != nil {
			return err
		}
		mapping := tx.Model(&entity.File2Document{}).Where("id = ? AND document_id = ?", e.MappingID, e.DocumentID)
		if e.FileID == "" {
			mapping = mapping.Where("(file_id IS NULL OR file_id = '')")
		} else {
			mapping = mapping.Where("file_id = ?", e.FileID)
		}
		return requireOne(mapping.Update("file_id", file.ID))
	})
	if err == nil {
		e.NewFile = file.ID
	}
	return err
}

func deref(p *string) string {
	if p == nil {
		return ""
	}
	return *p
}

func sortedRepairKeys[V any](m map[string]V) []string {
	keys := make([]string, 0, len(m))
	for k := range m {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	return keys
}
