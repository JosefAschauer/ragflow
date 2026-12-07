package dao

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"

	"ragflow/internal/common"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode"
	"ragflow/internal/forksettings"

	"gorm.io/gorm"
	"gorm.io/gorm/clause"
)

// ForkProfileDAO reads and writes the fork-owned profile tables.
type ForkProfileDAO struct{}

func NewForkProfileDAO() *ForkProfileDAO { return &ForkProfileDAO{} }

// Get returns the dataset's fork profile, or nil when the dataset has none.
func (ForkProfileDAO) Get(ctx context.Context, db *gorm.DB, kbID string) (*entity.ForkDatasetProfile, error) {
	var row entity.ForkDatasetProfile
	err := db.WithContext(ctx).Where("kb_id = ?", kbID).First(&row).Error
	if errors.Is(err, gorm.ErrRecordNotFound) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	return &row, nil
}

// Create writes the profile row; callers pass the dataset's create transaction.
func (ForkProfileDAO) Create(ctx context.Context, tx *gorm.DB, row *entity.ForkDatasetProfile) error {
	return tx.WithContext(ctx).Create(row).Error
}

// GetVisionSettings returns the dataset's recorded create-time vision settings,
// or nil when none are recorded. A dataset without a fork profile is an error.
func (d ForkProfileDAO) GetVisionSettings(ctx context.Context, db *gorm.DB, kbID string) (map[string]string, error) {
	profile, err := d.Get(ctx, db, kbID)
	if err != nil {
		return nil, err
	}
	if profile == nil {
		return nil, fmt.Errorf("dataset %s has no fork profile", kbID)
	}
	if len(profile.VisionSettings) == 0 {
		return nil, nil
	}
	settings := make(map[string]string, len(profile.VisionSettings))
	for key, value := range profile.VisionSettings {
		text, ok := value.(string)
		if !ok {
			return nil, fmt.Errorf("dataset %s: recorded vision setting %s is not a string", kbID, key)
		}
		settings[key] = text
	}
	return settings, nil
}

// SetVisionSettings records the dataset's create-time vision settings without
// a generation check: the lab-data import, inside the transaction that creates
// the dataset. A run records through RecordVisionSettingsAt.
func (ForkProfileDAO) SetVisionSettings(ctx context.Context, db *gorm.DB, kbID string, settings map[string]string) error {
	record := make(entity.JSONMap, len(settings))
	for key, value := range settings {
		record[key] = value
	}
	result := db.WithContext(ctx).Model(&entity.ForkDatasetProfile{}).Where("kb_id = ?", kbID).Update("vision_settings", record)
	if result.Error != nil {
		return result.Error
	}
	if result.RowsAffected == 0 {
		return fmt.Errorf("dataset %s has no fork profile", kbID)
	}
	return nil
}

// ErrSettingsGenerationChanged refuses a vision settings record of a run whose
// settings generation is no longer the dataset's (RecordVisionSettingsAt).
var ErrSettingsGenerationChanged = errors.New("the dataset's settings generation changed")

// RecordVisionSettingsAt records the create-time vision settings of a run
// that read the dataset's settings at settingsGeneration (P-RC267 U9, RC-544):
// in one transaction it locks the profile row (FOR UPDATE, by primary key)
// and writes the settings only while the row is still at that generation; a
// newer generation is ErrSettingsGenerationChanged and nothing is written. The
// caller holds the tenant lock that serializes vision collection creation.
func (ForkProfileDAO) RecordVisionSettingsAt(ctx context.Context, db *gorm.DB, kbID string, settingsGeneration int64, settings map[string]string) error {
	record := make(entity.JSONMap, len(settings))
	for key, value := range settings {
		record[key] = value
	}
	return db.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		var generations []int64
		if err := tx.Model(&entity.ForkDatasetProfile{}).Clauses(clause.Locking{Strength: "UPDATE"}).Where("kb_id = ?", kbID).
			Limit(1).Pluck("settings_generation", &generations).Error; err != nil {
			return err
		}
		if len(generations) == 0 {
			return fmt.Errorf("dataset %s has no fork profile", kbID)
		}
		if generations[0] != settingsGeneration {
			return fmt.Errorf("dataset %s is at settings generation %d, the run read %d: %w", kbID, generations[0], settingsGeneration,
				ErrSettingsGenerationChanged)
		}
		// The row exists under the lock: the affected-row count is not read (an
		// unchanged value affects 0 rows on MySQL without clientFoundRows).
		return tx.Model(&entity.ForkDatasetProfile{}).Where("kb_id = ?", kbID).Update("vision_settings", record).Error
	})
}

// SettingsGeneration returns the dataset's settings generation (Gate F F-f
// fence). A dataset without a fork profile is an error.
func (ForkProfileDAO) SettingsGeneration(ctx context.Context, db *gorm.DB, kbID string) (int64, error) {
	var values []int64
	if err := db.WithContext(ctx).Model(&entity.ForkDatasetProfile{}).Where("kb_id = ?", kbID).Limit(1).
		Pluck("settings_generation", &values).Error; err != nil {
		return 0, err
	}
	if len(values) == 0 {
		return 0, fmt.Errorf("dataset %s has no fork profile", kbID)
	}
	return values[0], nil
}

// profileWithVisionGeneration is a profile row with its knowledgebase's
// vision_generation.
type profileWithVisionGeneration struct {
	entity.ForkDatasetProfile
	VisionGeneration int32 `gorm:"column:vision_generation"`
}

// GetWithVisionGeneration returns the dataset's fork profile and its
// knowledgebase's vision_generation, read in one statement so the settings
// generation and the vision generation are one snapshot (P-RC267 D2), or nil
// when the dataset has no profile or no knowledgebase row.
func (ForkProfileDAO) GetWithVisionGeneration(ctx context.Context, db *gorm.DB, kbID string) (*entity.ForkDatasetProfile, int32, error) {
	var rows []profileWithVisionGeneration
	if err := db.WithContext(ctx).Model(&entity.ForkDatasetProfile{}).
		Select("fork_dataset_profile.*, knowledgebase.vision_generation").
		Joins("INNER JOIN knowledgebase ON knowledgebase.id = fork_dataset_profile.kb_id").
		Where("fork_dataset_profile.kb_id = ?", kbID).Limit(1).Find(&rows).Error; err != nil {
		return nil, 0, err
	}
	if len(rows) == 0 {
		return nil, 0, nil
	}
	return &rows[0].ForkDatasetProfile, rows[0].VisionGeneration, nil
}

// VisionConvergeRow is the vision quantization converge's row read (RC-357
// _read_row; P-RC267 U8 R4): the owner tenant, the vision generation and the
// fork config, from one statement over the join GetWithVisionGeneration uses,
// decoded as readProfileConfig does. It runs on DB itself, never on a caller's
// transaction, so a save committed on another connection is seen by the next
// read. found is false when the dataset or its profile is gone.
func (ForkProfileDAO) VisionConvergeRow(ctx context.Context, kbID string) (tenantID string, generation int32, config map[string]any, found bool, err error) {
	return visionConvergeRow(ctx, DB, kbID)
}

func visionConvergeRow(ctx context.Context, db *gorm.DB, kbID string) (string, int32, map[string]any, bool, error) {
	var rows []struct {
		TenantID         string         `gorm:"column:tenant_id"`
		VisionGeneration int32          `gorm:"column:vision_generation"`
		ParserConfig     sql.NullString `gorm:"column:parser_config"`
	}
	if err := db.WithContext(ctx).Model(&entity.ForkDatasetProfile{}).
		Select("knowledgebase.tenant_id, knowledgebase.vision_generation, fork_dataset_profile.parser_config").
		Joins("INNER JOIN knowledgebase ON knowledgebase.id = fork_dataset_profile.kb_id").
		Where("fork_dataset_profile.kb_id = ?", kbID).Limit(1).Find(&rows).Error; err != nil {
		return "", 0, nil, false, err
	}
	if len(rows) == 0 {
		return "", 0, nil, false, nil
	}
	config, err := forksettings.DecodeConfig([]byte(rows[0].ParserConfig.String))
	if err != nil {
		return "", 0, nil, false, fmt.Errorf("dataset %s fork config: %w: %w", kbID, errStoredForkConfig, err)
	}
	return rows[0].TenantID, rows[0].VisionGeneration, config, true, nil
}

// Generations returns the dataset's settings generation and its
// knowledgebase's vision_generation from one statement (P-RC267 D2). A
// dataset without a fork profile or a knowledgebase row is an error.
func (ForkProfileDAO) Generations(ctx context.Context, db *gorm.DB, kbID string) (int64, int32, error) {
	var rows []struct {
		SettingsGeneration int64 `gorm:"column:settings_generation"`
		VisionGeneration   int32 `gorm:"column:vision_generation"`
	}
	if err := db.WithContext(ctx).Model(&entity.ForkDatasetProfile{}).
		Select("fork_dataset_profile.settings_generation, knowledgebase.vision_generation").
		Joins("INNER JOIN knowledgebase ON knowledgebase.id = fork_dataset_profile.kb_id").
		Where("fork_dataset_profile.kb_id = ?", kbID).Limit(1).Find(&rows).Error; err != nil {
		return 0, 0, err
	}
	if len(rows) == 0 {
		return 0, 0, fmt.Errorf("dataset %s has no fork profile", kbID)
	}
	return rows[0].SettingsGeneration, rows[0].VisionGeneration, nil
}

// VisionState is the recorded vision settings and the settings generation of
// a dataset, as the settings route reads them inside UpdateConfig's
// transaction (the profile row is already held FOR UPDATE there).
type VisionState struct {
	Record     map[string]string
	Generation int64
}

// ReadVisionState reads the dataset's VisionState on db (the caller's
// transaction). A dataset without a fork profile is an error.
func (d ForkProfileDAO) ReadVisionState(ctx context.Context, db *gorm.DB, kbID string) (VisionState, error) {
	record, err := d.GetVisionSettings(ctx, db, kbID)
	if err != nil {
		return VisionState{}, err
	}
	generation, err := d.SettingsGeneration(ctx, db, kbID)
	if err != nil {
		return VisionState{}, err
	}
	return VisionState{Record: record, Generation: generation}, nil
}

// WriteVisionState stores the dataset's recorded vision settings (nil
// clears the record) and its settings generation on db, the settings
// route's UpdateConfig transaction, which holds the profile row FOR UPDATE
// (the row exists: UpdateConfig refuses a dataset without one).
func (ForkProfileDAO) WriteVisionState(ctx context.Context, db *gorm.DB, kbID string, state VisionState) error {
	var record entity.JSONMap
	if len(state.Record) > 0 {
		record = make(entity.JSONMap, len(state.Record))
		for key, value := range state.Record {
			record[key] = value
		}
	}
	return db.WithContext(ctx).Model(&entity.ForkDatasetProfile{}).Where("kb_id = ?", kbID).
		Updates(map[string]any{"vision_settings": record, "settings_generation": state.Generation}).Error
}

// GetDocumentConfig returns a document's fork parser_config overrides, or nil.
func (ForkProfileDAO) GetDocumentConfig(ctx context.Context, db *gorm.DB, docID string) (*entity.ForkDocumentConfig, error) {
	var row entity.ForkDocumentConfig
	err := db.WithContext(ctx).Where("doc_id = ?", docID).First(&row).Error
	if errors.Is(err, gorm.ErrRecordNotFound) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	return &row, nil
}

// errNoForkProfile: the dataset has no fork profile row.
var errNoForkProfile = errors.New("dataset has no fork profile")

// errStoredForkConfig: a stored fork config is not a JSON object (invalid
// JSON, or a JSON value other than an object or null).
var errStoredForkConfig = errors.New("stored fork config cannot be decoded")

type forkConfigRow struct {
	Key          string         `gorm:"column:k"`
	Profile      string         `gorm:"column:profile"`
	ParserConfig sql.NullString `gorm:"column:parser_config"`
}

// readProfileConfig reads the dataset's profile marker and config with the
// fork ports' value model (forksettings.DecodeConfig: json.Number, so a
// stored 2.0 stays a float token); lock holds the profile row FOR UPDATE.
func readProfileConfig(ctx context.Context, db *gorm.DB, kbID string, lock bool) (*forkConfigRow, map[string]any, error) {
	q := db.WithContext(ctx)
	if lock {
		q = q.Clauses(clause.Locking{Strength: "UPDATE"})
	}
	var rows []forkConfigRow
	err := q.Table(entity.ForkDatasetProfile{}.TableName()).
		Select("kb_id AS k, profile, parser_config").Where("kb_id = ?", kbID).Limit(1).Find(&rows).Error
	if err != nil {
		return nil, nil, err
	}
	if len(rows) == 0 {
		return nil, nil, nil
	}
	config, err := forksettings.DecodeConfig([]byte(rows[0].ParserConfig.String))
	if err != nil {
		return nil, nil, fmt.Errorf("dataset %s fork config: %w: %w", kbID, errStoredForkConfig, err)
	}
	return &rows[0], config, nil
}

// ProfileConfig returns the dataset's profile marker and fork config
// (decoded as in readProfileConfig); found is false when the dataset has no
// fork profile.
func (ForkProfileDAO) ProfileConfig(ctx context.Context, db *gorm.DB, kbID string) (profile string, config map[string]any, found bool, err error) {
	row, config, err := readProfileConfig(ctx, db, kbID, false)
	if err != nil || row == nil {
		return "", nil, false, err
	}
	return row.Profile, config, true, nil
}

// LockProfileConfig is ProfileConfig with the profile row held FOR UPDATE on
// tx (rebase invariant L18: after the document and knowledgebase rows).
func (ForkProfileDAO) LockProfileConfig(ctx context.Context, tx *gorm.DB, kbID string) (config map[string]any, found bool, err error) {
	row, config, err := readProfileConfig(ctx, tx, kbID, true)
	if err != nil || row == nil {
		return nil, false, err
	}
	return config, true, nil
}

// ProfileConfig is one dataset's profile marker and fork config.
type ProfileConfig struct {
	Profile string
	Config  map[string]any
}

// ProfileConfigs returns the profile markers and fork configs of the given
// datasets in one query, decoded as in readProfileConfig; a dataset without a
// profile is absent from the map, and one undecodable config fails the call
// (as ProfileConfig does for the detail).
func (ForkProfileDAO) ProfileConfigs(ctx context.Context, db *gorm.DB, kbIDs []string) (map[string]ProfileConfig, error) {
	out := make(map[string]ProfileConfig, len(kbIDs))
	if len(kbIDs) == 0 {
		return out, nil
	}
	var rows []forkConfigRow
	err := db.WithContext(ctx).Table(entity.ForkDatasetProfile{}.TableName()).
		Select("kb_id AS k, profile, parser_config").Where("kb_id IN ?", kbIDs).Find(&rows).Error
	if err != nil {
		return nil, err
	}
	for _, row := range rows {
		config, err := forksettings.DecodeConfig([]byte(row.ParserConfig.String))
		if err != nil {
			return nil, fmt.Errorf("dataset %s fork config: %w: %w", row.Key, errStoredForkConfig, err)
		}
		out[row.Key] = ProfileConfig{Profile: row.Profile, Config: config}
	}
	return out, nil
}

// UpdateConfig is the one writer of a dataset's fork config (Gate F F17): in
// one transaction (a savepoint when db is already one) it holds the profile
// row FOR UPDATE, decodes the stored config, and stores the full config
// apply returns. A result equal to the stored config (same JSON) writes
// nothing. A dataset without a profile is errNoForkProfile. Lock order
// (rebase invariant L18): document rows, knowledgebase row, profile row,
// fork_object_inventory, fork_document_config; a caller that also locks the
// knowledgebase row locks it first, as InsertDocument does.
func (ForkProfileDAO) UpdateConfig(ctx context.Context, db *gorm.DB, kbID string,
	apply func(tx *gorm.DB, stored map[string]any) (map[string]any, error)) error {
	return db.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		row, stored, err := readProfileConfig(ctx, tx, kbID, true)
		if err != nil {
			return err
		}
		if row == nil {
			return fmt.Errorf("%w: %s", errNoForkProfile, kbID)
		}
		before, err := json.Marshal(stored)
		if err != nil {
			return err
		}
		next, err := apply(tx, stored)
		if err != nil {
			return err
		}
		after, err := json.Marshal(next)
		if err != nil {
			return err
		}
		if string(after) == string(before) {
			return nil
		}
		return tx.Model(&entity.ForkDatasetProfile{}).Where("kb_id = ?", kbID).
			Update("parser_config", entity.JSONMap(next)).Error
	})
}

// SnapshotDocumentConfig writes a new document's fork config inside the
// caller's insert transaction: a full snapshot of the dataset's fork config
// with the caller's override keys over it (forksettings.UploadSnapshot),
// read under the profile row lock so a concurrent config write is either
// wholly before or wholly after it. It is the only creator of
// fork_document_config rows besides the lab-data importer, which copies
// production's full rows (pinned by TestForkDocumentConfigHasOneCreator). A
// dataset without a profile gets no row (nil snapshot).
func (ForkProfileDAO) SnapshotDocumentConfig(ctx context.Context, tx *gorm.DB, docID, kbID string, override map[string]any) (map[string]any, error) {
	row, config, err := readProfileConfig(ctx, tx, kbID, true)
	if err != nil {
		return nil, fmt.Errorf("read fork config of dataset %s: %w", kbID, err)
	}
	if row == nil {
		return nil, nil
	}
	snapshot := forksettings.UploadSnapshot(config, override)
	record := &entity.ForkDocumentConfig{DocID: docID, KbID: kbID, ParserConfig: entity.JSONMap(snapshot)}
	if err := tx.WithContext(ctx).Create(record).Error; err != nil {
		return nil, fmt.Errorf("write fork config of document %s: %w", docID, err)
	}
	return snapshot, nil
}

// ErrNoDocumentConfig: a fork-profile document has no fork_document_config
// row to merge into. Rows are created only whole (SnapshotDocumentConfig, the
// backfill), so a writer refuses instead of creating a partial one (Gate F
// F2).
var ErrNoDocumentConfig = errors.New("document has no fork configuration row (fork_document_config); it was never snapshotted")

// UpdateDocumentConfig is the one writer that changes an existing document's
// fork config (Gate F F2/F18: the document PATCH and apply_kb): in one
// transaction (a savepoint when db is already one) it holds the document's
// fork_document_config row FOR UPDATE, decodes it with the ports' value model,
// and stores the full config apply returns when apply reports a write. It
// never creates a row: a document without one is ErrNoDocumentConfig. A
// result equal to the stored config (same JSON) writes nothing. It returns
// the config after the call. Lock order (rebase invariant L18): a caller that
// also locks the document, knowledgebase or profile row locks them first.
func (ForkProfileDAO) UpdateDocumentConfig(ctx context.Context, db *gorm.DB, docID string,
	apply func(tx *gorm.DB, stored map[string]any) (map[string]any, bool, error)) (map[string]any, error) {
	var after map[string]any
	err := db.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		var rows []forkConfigRow
		err := tx.WithContext(ctx).Clauses(clause.Locking{Strength: "UPDATE"}).
			Table(entity.ForkDocumentConfig{}.TableName()).
			Select("doc_id AS k, parser_config").Where("doc_id = ?", docID).Limit(1).Find(&rows).Error
		if err != nil {
			return err
		}
		if len(rows) == 0 {
			return fmt.Errorf("%w: %s", ErrNoDocumentConfig, docID)
		}
		stored, err := forksettings.DecodeConfig([]byte(rows[0].ParserConfig.String))
		if err != nil {
			return fmt.Errorf("document %s fork config: %w: %w", docID, errStoredForkConfig, err)
		}
		before, err := json.Marshal(stored)
		if err != nil {
			return err
		}
		next, write, err := apply(tx, stored)
		if err != nil {
			return err
		}
		after = stored
		if !write {
			return nil
		}
		text, err := json.Marshal(next)
		if err != nil {
			return err
		}
		after = next
		if string(text) == string(before) {
			return nil
		}
		return tx.Model(&entity.ForkDocumentConfig{}).Where("doc_id = ?", docID).
			Update("parser_config", entity.JSONMap(next)).Error
	})
	if err != nil {
		return nil, err
	}
	return after, nil
}

// DocumentConfigs returns the fork configs of the given documents of one
// dataset, decoded as in readProfileConfig; a document without a row is
// absent from the map.
func (ForkProfileDAO) DocumentConfigs(ctx context.Context, db *gorm.DB, kbID string, docIDs []string) (map[string]map[string]any, error) {
	out := make(map[string]map[string]any, len(docIDs))
	if len(docIDs) == 0 {
		return out, nil
	}
	var rows []forkConfigRow
	err := db.WithContext(ctx).Table(entity.ForkDocumentConfig{}.TableName()).
		Select("doc_id AS k, parser_config").Where("kb_id = ? AND doc_id IN ?", kbID, docIDs).Find(&rows).Error
	if err != nil {
		return nil, err
	}
	for _, row := range rows {
		config, err := forksettings.DecodeConfig([]byte(row.ParserConfig.String))
		if err != nil {
			return nil, fmt.Errorf("document %s fork config: %w", row.Key, err)
		}
		out[row.Key] = config
	}
	return out, nil
}

// DeleteByDataset removes a dataset's profile, its fork object inventory and
// its documents' configs, in the lock order of rebase invariant L18 (profile,
// inventory, document configs). The caller deletes the knowledgebase row
// before it: the backfill holds a profile row and then inserts document
// configs, so taking the document-config range first could invert with it.
func (ForkProfileDAO) DeleteByDataset(ctx context.Context, db *gorm.DB, kbID string) error {
	if err := db.WithContext(ctx).Where("kb_id = ?", kbID).Delete(&entity.ForkDatasetProfile{}).Error; err != nil {
		return err
	}
	if err := db.WithContext(ctx).Where("kb_id = ?", kbID).Delete(&entity.ForkObjectInventory{}).Error; err != nil {
		return err
	}
	return db.WithContext(ctx).Where("kb_id = ?", kbID).Delete(&entity.ForkDocumentConfig{}).Error
}

// DeleteDocumentConfigs removes documents' fork parser_config overrides.
func (ForkProfileDAO) DeleteDocumentConfigs(ctx context.Context, db *gorm.DB, docIDs []string) error {
	if len(docIDs) == 0 {
		return nil
	}
	return db.WithContext(ctx).Where("doc_id IN ?", docIDs).Delete(&entity.ForkDocumentConfig{}).Error
}

// CheckForkProfiles is the startup check of a process that serves upstream
// paths (api, ingestor, admin, syncer): with fork mode off, a database that
// holds any fork profile refuses the start, since the process would answer
// "no fork profile" for every dataset without reading (internal/forkprofile).
// docEngineType names the effective engine in the message. Fork mode on
// reads nothing.
func CheckForkProfiles(ctx context.Context, db *gorm.DB, docEngineType string) error {
	if forkmode.Enabled() {
		return nil
	}
	var n int64
	if err := db.WithContext(ctx).Model(&entity.ForkDatasetProfile{}).Count(&n).Error; err != nil {
		return fmt.Errorf("fork mode check: count fork dataset profiles: %w", err)
	}
	if n == 0 {
		return nil
	}
	return fmt.Errorf("fork mode is off (document engine %q) but fork_dataset_profile holds %d row(s): "+
		"set doc_engine: qdrant in the service_conf every process of the stack reads (and DOC_ENGINE=qdrant "+
		"where a deployment sets that variable, which overrides service_conf), or delete those datasets "+
		"with fork mode on; an engine change stops the whole stack, and a lab-data import, its rollback "+
		"or a backup restore runs with the app stopped", docEngineType, n)
}

// AnyForkProfile reports whether any of the datasets carries a fork profile.
func (ForkProfileDAO) AnyForkProfile(ctx context.Context, db *gorm.DB, kbIDs []string) (bool, error) {
	if len(kbIDs) == 0 {
		return false, nil
	}
	var n int64
	err := db.WithContext(ctx).Model(&entity.ForkDatasetProfile{}).Where("kb_id IN ?", kbIDs).Count(&n).Error
	return n > 0, err
}

// ForkScope classifies a retrieval's datasets by the fork profile.
type ForkScope int

const (
	// ForkNone: no dataset carries the fork profile.
	ForkNone ForkScope = iota
	// ForkAll: every dataset carries it.
	ForkAll
	// ForkMixed: some do, some do not.
	ForkMixed
)

// Classify reports whether none, all or some of the datasets carry a fork
// profile, comparing the distinct ids (a request may repeat one). No ids is
// ForkNone.
func (ForkProfileDAO) Classify(ctx context.Context, db *gorm.DB, kbIDs []string) (ForkScope, error) {
	distinct := map[string]bool{}
	for _, id := range kbIDs {
		distinct[id] = true
	}
	if len(distinct) == 0 {
		return ForkNone, nil
	}
	var profiled []string
	if err := db.WithContext(ctx).Model(&entity.ForkDatasetProfile{}).Where("kb_id IN ?", kbIDs).
		Distinct().Pluck("kb_id", &profiled).Error; err != nil {
		return ForkNone, fmt.Errorf("fork profile classification: %w", err)
	}
	// A row the database matched under its collation but spelled otherwise
	// counts as profiled and not as the request's id: never ForkNone.
	matched := 0
	for _, id := range profiled {
		if distinct[id] {
			matched++
		}
	}
	switch {
	case len(profiled) == 0:
		return ForkNone, nil
	case matched == len(distinct):
		return ForkAll, nil
	}
	return ForkMixed, nil
}

// The lab's named refusals of upstream paths over fork-profile datasets
// (Gate Q1, plan q1d3 v4 C3 and C12). No text contains "not_found", "401" or
// "unauthorized", which upstream's error mappings react to.
var (
	// ErrForkRetrieval refuses an upstream retrieval entry over fork datasets
	// when the query workers are off: they serve these datasets.
	ErrForkRetrieval = errors.New("fork datasets are retrieved by the query workers (fork_sidecar.query) (lab refusal fork_retrieval)")
	// ErrForkMixedRetrieval refuses a retrieval over fork-profile and other
	// datasets at once.
	ErrForkMixedRetrieval = errors.New("a retrieval cannot mix fork-profile and other datasets (lab refusal fork_profile_mixed)")
	// ErrForkNavigation refuses dataset navigation over fork-profile datasets:
	// the navigation tree of a fork dataset is not built yet.
	ErrForkNavigation = errors.New("dataset navigation is not served over fork-profile datasets yet (lab refusal fork_navigation)")
	// ErrForkChat refuses a chat over fork-profile datasets on every chat entry
	// but the served one (POST /api/v1/chat/completions with answer workers,
	// W2d); a coded error so every chat route answers it in its envelope.
	ErrForkChat = common.NewCodedError(common.CodeDataError, "fork-profile chats are served on POST /api/v1/chat/completions (lab refusal fork_profile_chat)")
	// ErrForkDocumentPatch refuses an upstream write of a fork-profile
	// document's parser columns: its config is the fork row (L31), written by
	// the fork's document PATCH.
	ErrForkDocumentPatch = errors.New("fork-profile documents are configured through the fork's document PATCH (lab refusal fork_document_patch)")
)

// ForkGuard is the predicate a retrieval entry holds: nil when none of kbIDs
// carries a fork profile, the entry's refusal when one does, the database
// error otherwise. A nil db means the process-wide DB. forkprofile.Guard
// builds it.
type ForkGuard func(ctx context.Context, db *gorm.DB, kbIDs []string) error

// GetByNameAndKBID returns the dataset's documents with that name, as the
// fork's DocumentService.query(name=..., kb_id=...) does (the database's
// collation decides case); the fork's document PATCH and the empty-document
// create read it for their duplicate-name refusals.
func (dao *DocumentDAO) GetByNameAndKBID(ctx context.Context, db *gorm.DB, name, kbID string) ([]*entity.Document, error) {
	var docs []*entity.Document
	err := db.WithContext(ctx).Where("name = ? AND kb_id = ?", name, kbID).Find(&docs).Error
	return docs, err
}
