package abstain

import (
	"context"
	"errors"
	"fmt"
	"net/http"
	"os"
	"path/filepath"
	"strconv"
	"time"

	"gorm.io/gorm"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/forkeval"
	"ragflow/internal/forkeval/store"
	"ragflow/internal/forkquery/worker"
	"ragflow/internal/ingestion/forkindex"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/server/config"
	"ragflow/internal/storage"
	"ragflow/internal/visioncanonical"
)

// SQLReads are the commands' reads over the lab's database.
type SQLReads struct {
	DB *gorm.DB
}

func (r SQLReads) KB(ctx context.Context, kbID string) (*entity.Knowledgebase, error) {
	var kb entity.Knowledgebase
	err := r.DB.WithContext(ctx).Where("id = ?", kbID).Take(&kb).Error
	if errors.Is(err, gorm.ErrRecordNotFound) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	return &kb, nil
}

func (r SQLReads) Profile(ctx context.Context, kbID string) (*entity.ForkDatasetProfile, error) {
	return dao.NewForkProfileDAO().Get(ctx, r.DB, kbID)
}

// doneLimit is the DONE scan's one page, as the fork's (export :50-53): a
// single read, so documents sharing a create_time are neither repeated nor
// skipped across pages.
const doneLimit = 1_000_000

func (r SQLReads) DoneDocuments(ctx context.Context, kbID string) ([]string, error) {
	rows, _, err := dao.NewDocumentDAO().ListByKBIDWithOptions(ctx, r.DB, dao.DocumentListOptions{KbID: kbID,
		RunStatuses: []string{common.COMPLETED}, OrderBy: "create_time", Desc: true, Offset: 0, Limit: doneLimit})
	if err != nil {
		return nil, err
	}
	ids := make([]string, 0, len(rows))
	for _, row := range rows {
		ids = append(ids, row.ID)
	}
	return ids, nil
}

func (r SQLReads) Document(ctx context.Context, docID string) (*entity.Document, error) {
	var doc entity.Document
	err := r.DB.WithContext(ctx).Where("id = ?", docID).Take(&doc).Error
	if errors.Is(err, gorm.ErrRecordNotFound) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	return &doc, nil
}

func (r SQLReads) IngestionStatus(ctx context.Context, docID string) (string, *string, error) {
	return dao.NewDocumentDAO().DocumentIngestionStatus(ctx, r.DB, docID)
}

func (r SQLReads) DocumentConfig(ctx context.Context, docID string) (*entity.ForkDocumentConfig, error) {
	return dao.NewForkProfileDAO().GetDocumentConfig(ctx, r.DB, docID)
}

func (r SQLReads) DatasetObjectInventory(ctx context.Context, kbID string) ([][2]string, error) {
	return forkrun.SQLStore{DB: r.DB}.DatasetObjectInventory(ctx, kbID)
}

// NewCommands builds the commands from the lab configuration (fork_sidecar,
// its eval_store and abstain blocks, the Qdrant endpoint), the database and
// the object storage. It spawns nothing.
func NewCommands(sidecar config.ForkSidecarConfig, qdrantURL string, db *gorm.DB, objects storage.Storage) (*Commands, error) {
	if !sidecar.Enabled() {
		return nil, errors.New("fork_sidecar is not configured")
	}
	if !sidecar.EvalStore.Enabled() {
		return nil, errors.New("fork_sidecar.eval_store is not configured")
	}
	if err := forkeval.CheckStore(sidecar.EvalStore); err != nil {
		return nil, err
	}
	if sidecar.ChatModel != config.ForkChatModelStub && sidecar.ChatModel != config.ForkChatModelCloud {
		return nil, fmt.Errorf("fork_sidecar.chat_model %q is neither stub nor cloud", sidecar.ChatModel)
	}
	if objects == nil {
		return nil, errors.New("object storage is not initialised")
	}
	manifest, err := os.ReadFile(filepath.Join(sidecar.Dir, "manifest.json"))
	if err != nil {
		return nil, fmt.Errorf("read sidecar manifest: %w", err)
	}
	catalog, err := forkrun.LoadFactoryCatalog(sidecar.Dir, manifest)
	if err != nil {
		return nil, err
	}
	endpoints := make([]string, len(sidecar.Abstain.Endpoints))
	for i, e := range sidecar.Abstain.Endpoints {
		endpoints[i] = e.Host + ":" + strconv.Itoa(e.Port)
	}
	sql := forkrun.SQLStore{DB: db, Objects: objects}
	process := &forkrun.ProcessSidecar{
		Command: visioncanonical.Command{Executable: sidecar.Python, Args: []string{"-B", filepath.Join(sidecar.Dir, "canonical.py")},
			Env: sidecar.Env, Dir: sidecar.Dir},
		Limits:     forkrun.ProcessLimits(),
		QdrantURL:  qdrantURL,
		HTTPClient: &http.Client{Timeout: 120 * time.Second},
		State:      forkindex.SQLStateStore{DB: db, DAO: dao.NewSystemSettingsDAO()},
		Tasks:      forkindex.SQLTaskCheckpoint{DB: db, DAO: dao.NewTaskDAO()},
		// Neither attempt admits a delete; a reach is a wiring bug.
		RemoveObj: func(context.Context, string, string) error {
			return errors.New("abstain: no object is removed")
		},
		StopTimeout: 150 * time.Second,
	}
	return &Commands{
		Reads:        SQLReads{DB: db},
		Store:        store.New(sidecar.EvalStore, nil, nil),
		Sidecar:      process,
		Models:       forkrun.ChatModelResolver{DB: db, CatalogMaxTokens: catalog.MaxTokens},
		ChatMode:     sidecar.ChatModel,
		ChatStubURL:  sidecar.ChatStubURL,
		ChatKey:      func() error { return forkrun.RequireChatKey("") },
		Endpoints:    endpoints,
		Settings:     worker.Settings{Qdrant: worker.QdrantSettings(sidecar.QdrantTextSparse)},
		GetObject:    sql.GetObject,
		ObjectExists: sql.ObjectExists,
		Now:          time.Now,
		Stdout:       os.Stdout,
		Stderr:       os.Stderr,
	}, nil
}
