package entity

// ForkProfileV1 is the profile a dataset carries when the fork's sidecar owns
// its parsing and indexing (rebase invariant L18).
const ForkProfileV1 = "fork-python-v1"

// ForkDatasetProfile marks a dataset as fork-profile and holds the fork's own
// dataset parser_config (flat fork keys such as layout_recognize and
// task_page_size). It is kept apart from the component-scoped
// knowledgebase.parser_config, which upstream rebuilds from the pipeline DSL.
// The row is written in the dataset's create transaction with the fork's
// full create-time config. Profile is the routing marker and never changes;
// ParserConfig is the fork's writable dataset config, written only through
// ForkProfileDAO.UpdateConfig under the row's FOR UPDATE lock (rebase
// invariant L18).
type ForkDatasetProfile struct {
	KbID         string  `gorm:"column:kb_id;primaryKey;size:32" json:"kb_id"`
	Profile      string  `gorm:"column:profile;size:32;not null" json:"profile"`
	ParserConfig JSONMap `gorm:"column:parser_config;type:longtext" json:"parser_config"`
	// VisionSettings is the create-time snapshot of the vision settings that
	// change the dataset's vision collection (quantization, sparse mode and
	// model, vision_retrieval_id), written by the gateway just before the
	// collection is created and checked before every vision write; the
	// settings route reconciles it with every vision-setting change, so it
	// always describes the collection (Gate F F-f). It is empty while the
	// dataset has no vision collection, and removed with the profile.
	VisionSettings JSONMap `gorm:"column:vision_settings;type:longtext" json:"vision_settings"`
	// SettingsGeneration counts the dataset's vision-setting changes: the
	// settings route increments it with every change of a
	// VISION_PARSER_CONFIG_KEYS key, under the tenant index lock, and a run's
	// index calls compare it with the value the run read with its
	// configuration (Gate F F-f fence).
	SettingsGeneration int64 `gorm:"column:settings_generation;not null;default:0" json:"settings_generation"`
	BaseModel
}

func (ForkDatasetProfile) TableName() string { return "fork_dataset_profile" }

// ForkDocumentConfig holds a fork-profile document's own parser_config: a full
// snapshot of the dataset's config, written in the document's insert
// transaction (ForkProfileDAO.SnapshotDocumentConfig), that replaces the
// dataset's for the document's runs, as the fork's document row does (no
// merge). Later writers only merge into the existing row.
type ForkDocumentConfig struct {
	DocID        string  `gorm:"column:doc_id;primaryKey;size:32" json:"doc_id"`
	KbID         string  `gorm:"column:kb_id;size:32;not null;index:idx_fork_document_config_kb_id" json:"kb_id"`
	ParserConfig JSONMap `gorm:"column:parser_config;type:longtext" json:"parser_config"`
	BaseModel
}

func (ForkDocumentConfig) TableName() string { return "fork_document_config" }

// ForkObjectInventory lists every object a fork run may have stored for a
// document. A row is written before its object is stored, so the document
// purge finds every object even when the run failed mid-range.
type ForkObjectInventory struct {
	DocID  string `gorm:"column:doc_id;primaryKey;size:32" json:"doc_id"`
	Bucket string `gorm:"column:bucket;primaryKey;size:64" json:"bucket"`
	Key    string `gorm:"column:object_key;primaryKey;size:255" json:"object_key"`
	KbID   string `gorm:"column:kb_id;size:32;not null;index:idx_fork_object_inventory_kb_id" json:"kb_id"`
	TaskID string `gorm:"column:task_id;size:32;not null" json:"task_id"`
	BaseModel
}

func (ForkObjectInventory) TableName() string { return "fork_object_inventory" }

// ForkEnrichmentDecision is one settled residual-VLM decision of a document's
// artifact enrichment (the fork's _DecisionStore hash, artifact_enrichment.py),
// keyed by the candidate's field (xxh64 of its content and parse generation).
// Decision is merge, split or abstain; IDsJSON the merged member ids as a JSON
// list, NULL otherwise. Go-only: the gateway's decisions route writes it and the
// document purge deletes it with the document.
type ForkEnrichmentDecision struct {
	KbID      string  `gorm:"column:kb_id;primaryKey;size:32" json:"kb_id"`
	DocID     string  `gorm:"column:doc_id;primaryKey;size:32" json:"doc_id"`
	Field     string  `gorm:"column:field;primaryKey;size:16" json:"field"`
	Decision  string  `gorm:"column:decision;size:16;not null" json:"decision"`
	IDsJSON   *string `gorm:"column:ids_json;type:longtext" json:"ids_json,omitempty"`
	ModelName string  `gorm:"column:model_name;size:128;not null;default:''" json:"model_name"`
	BaseModel
}

func (ForkEnrichmentDecision) TableName() string { return "fork_enrichment_decision" }
