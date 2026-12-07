package labdata

import (
	"bytes"
	"context"
	"crypto/sha256"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"reflect"
	"regexp"
	"strings"
	"syscall"
	"time"

	"ragflow/internal/dao"
	"ragflow/internal/engine/qdrant"
	"ragflow/internal/entity"

	gormmysql "gorm.io/driver/mysql"
	"gorm.io/gorm"
	"gorm.io/gorm/logger"
)

// ImportMode is import (every target absent), resume (continue a journal) or
// rollback (delete what the journal recorded).
type ImportMode string

const (
	ModeImport   ImportMode = "import"
	ModeResume   ImportMode = "resume"
	ModeRollback ImportMode = "rollback"
)

// ImportConfig is everything the import needs; secrets are file paths.
type ImportConfig struct {
	// Dir is the export directory; the import only reads it.
	Dir string
	// StateDir holds import_journal.jsonl and import_report.json; it defaults
	// to Dir. The export dir is mounted read-only, StateDir writable.
	StateDir          string
	Targets           *LabTargets
	MySQLUser         string
	MySQLPasswordFile string
	Objects           ObjectConfig
	// Confirm must equal the export manifest's sha256 (LAB_IMPORT_CONFIRM).
	Confirm string
	Mode    ImportMode
	// QdrantImage is the lab Qdrant image id (docker inspect qdrant-go); it
	// must equal the production image id the manifest recorded.
	QdrantImage string
	Defaults    TenantDefaults
	// UpsertBytes bounds one upsert request's JSON size (Qdrant's
	// max_request_size_mb is 32 by default).
	UpsertBytes int
	Log         func(format string, args ...any)
}

// objectGroup is how many objects one journal entry covers: the journal is
// synced to disk per entry, so per-object entries would cost one sync each.
const objectGroup = 256

// journalRow names one SQL row the import creates.
type journalRow struct {
	Table string            `json:"table"`
	Where map[string]string `json:"where"`
}

// journalEntry is one line of import_journal.jsonl. A begin entry is written
// (and synced) before the write it covers, a done entry after it.
type journalEntry struct {
	At    time.Time    `json:"at"`
	Kind  string       `json:"kind"` // header, objects, collection, batch, sql, rollback
	Key   string       `json:"key"`
	State string       `json:"state,omitempty"` // begin, done
	Keys  []string     `json:"keys,omitempty"`  // objects: "<bucket>/<key>" of the group
	Rows  []journalRow `json:"rows,omitempty"`  // sql: the phase's rows
	Mode  ImportMode   `json:"mode,omitempty"`
	Sum   string       `json:"manifest_sha256,omitempty"`
}

type journal struct {
	path string
	file *os.File
	// lock holds journalLockName exclusively until close.
	lock  *os.File
	begun map[string]bool
	done  map[string]bool
	all   []journalEntry
	// torn is the length of the unfinished final line openJournal cut.
	torn int64
}

const (
	journalName     = "import_journal.jsonl"
	journalLockName = "import.lock"
)

// lockStateDir takes an exclusive, non-blocking flock on the state
// directory's lock file, so a second importer on the same state directory
// refuses instead of truncating or interleaving the journal. The lock is a
// sibling file, not the journal: import renames a rolled-back journal, and a
// lock on its inode would not exclude a process that opens the new one.
func lockStateDir(dir string) (*os.File, error) {
	path := filepath.Join(dir, journalLockName)
	f, err := os.OpenFile(path, os.O_CREATE|os.O_RDWR, 0o600)
	if err != nil {
		return nil, err
	}
	if err := syscall.Flock(int(f.Fd()), syscall.LOCK_EX|syscall.LOCK_NB); err != nil {
		f.Close()
		if errors.Is(err, syscall.EWOULDBLOCK) {
			return nil, fmt.Errorf("journal lock %s is held: another importer uses this state directory", path)
		}
		return nil, fmt.Errorf("journal lock %s: %w", path, err)
	}
	return f, nil
}

// openJournal locks the state directory and opens the journal for a mode.
// import starts a new journal: an existing one is refused unless it ends in a
// completed rollback, which is kept under a new name. resume and rollback need
// the journal of this export. The lock is held until close.
func openJournal(path string, mode ImportMode, manifestSum string) (_ *journal, err error) {
	lock, err := lockStateDir(filepath.Dir(path))
	if err != nil {
		return nil, err
	}
	defer func() {
		if err != nil {
			lock.Close()
		}
	}()
	j := &journal{path: path, lock: lock, begun: map[string]bool{}, done: map[string]bool{}}
	entries, complete, err := readJournal(path)
	switch {
	case err == nil:
		if len(entries) == 0 || entries[0].Kind != "header" || entries[0].Sum != manifestSum {
			return nil, fmt.Errorf("journal %s does not belong to this export", path)
		}
		if mode == ModeImport {
			last := entries[len(entries)-1]
			if last.Kind != "rollback" || last.State != "done" {
				return nil, fmt.Errorf("journal %s exists: use resume or rollback", path)
			}
			kept := strings.TrimSuffix(path, ".jsonl") + "." + time.Now().UTC().Format("20060102T150405Z") + ".rolledback.jsonl"
			if err := os.Rename(path, kept); err != nil {
				return nil, err
			}
			break
		}
		// Cut a torn final line, so the next entry starts on a line of its own.
		info, err := os.Stat(path)
		if err != nil {
			return nil, err
		}
		if j.torn = info.Size() - complete; j.torn > 0 {
			if err := os.Truncate(path, complete); err != nil {
				return nil, err
			}
		}
		j.all = entries
		for _, e := range entries {
			j.mark(e)
		}
	case !errors.Is(err, os.ErrNotExist):
		return nil, err
	case mode != ModeImport:
		return nil, fmt.Errorf("journal %s is missing; %s needs one", path, mode)
	}
	f, err := os.OpenFile(path, os.O_CREATE|os.O_WRONLY|os.O_APPEND, 0o600)
	if err != nil {
		return nil, err
	}
	j.file = f
	if len(j.all) == 0 {
		if err := j.write(journalEntry{Kind: "header", Mode: mode, Sum: manifestSum}); err != nil {
			f.Close()
			return nil, err
		}
	}
	return j, nil
}

// readJournal parses the journal and returns the length of its complete
// lines. write appends an entry and its newline in one write, so a final line
// without a newline is a write the process did not finish (killed, disk full):
// it is not an entry and is ignored. Dropping it is safe: a begin entry is
// synced before its write starts, so a torn begin means that write never
// started, and a torn done entry only makes resume repeat and re-check its
// step. Every newline-terminated line must parse.
func readJournal(path string) ([]journalEntry, int64, error) {
	data, err := os.ReadFile(path)
	if err != nil {
		return nil, 0, err
	}
	var out []journalEntry
	complete := int64(0)
	for rest := data; ; {
		end := bytes.IndexByte(rest, '\n')
		if end < 0 {
			break
		}
		line := rest[:end]
		rest = rest[end+1:]
		if len(line) > 0 {
			var e journalEntry
			if err := json.Unmarshal(line, &e); err != nil {
				return nil, 0, fmt.Errorf("journal %s at byte %d: %w", path, complete, err)
			}
			out = append(out, e)
		}
		complete += int64(end + 1)
	}
	return out, complete, nil
}

func (j *journal) mark(e journalEntry) {
	switch e.State {
	case "begin":
		j.begun[e.Kind+":"+e.Key] = true
	case "done":
		j.done[e.Kind+":"+e.Key] = true
	}
}

func (j *journal) write(e journalEntry) error {
	e.At = time.Now().UTC()
	data, err := json.Marshal(e)
	if err != nil {
		return err
	}
	if _, err := j.file.Write(append(data, '\n')); err != nil {
		return err
	}
	if err := j.file.Sync(); err != nil {
		return err
	}
	j.all = append(j.all, e)
	j.mark(e)
	return nil
}

func (j *journal) isDone(kind, key string) bool { return j.done[kind+":"+key] }
func (j *journal) began(kind, key string) bool  { return j.begun[kind+":"+key] }

// close closes the journal and releases the state directory lock.
func (j *journal) close() error {
	if j == nil {
		return nil
	}
	var err error
	if j.file != nil {
		err = j.file.Close()
	}
	if j.lock != nil {
		if lockErr := j.lock.Close(); err == nil {
			err = lockErr
		}
	}
	return err
}

// sqlRow is one planned lab row: how to create it and how to find it. A row
// without Create is created by another row's Create (the same transaction)
// and listed for the absence check, verification and rollback.
type sqlRow struct {
	Table  string
	Where  map[string]string
	Create func(tx *gorm.DB) error
}

func (r sqlRow) key() string {
	keys := sortedKeys(r.Where)
	parts := make([]string, len(keys))
	for i, k := range keys {
		parts[i] = k + "=" + r.Where[k]
	}
	return r.Table + "[" + strings.Join(parts, ",") + "]"
}

var sqlIdent = regexp.MustCompile(`^[a-z_][a-z0-9_]*$`)

func whereClause(where map[string]string) (string, []any, error) {
	if len(where) == 0 {
		return "", nil, errors.New("empty where")
	}
	keys := sortedKeys(where)
	parts := make([]string, len(keys))
	args := make([]any, len(keys))
	for i, k := range keys {
		if !sqlIdent.MatchString(k) {
			return "", nil, fmt.Errorf("bad column %q", k)
		}
		parts[i] = "`" + k + "` = ?"
		args[i] = where[k]
	}
	return strings.Join(parts, " AND "), args, nil
}

func countRows(db *gorm.DB, table string, where map[string]string) (int64, error) {
	if !sqlIdent.MatchString(table) {
		return 0, fmt.Errorf("bad table %q", table)
	}
	clause, args, err := whereClause(where)
	if err != nil {
		return 0, err
	}
	var n int64
	err = db.Table(table).Where(clause, args...).Count(&n).Error
	return n, err
}

func deleteRows(db *gorm.DB, table string, where map[string]string) error {
	if !sqlIdent.MatchString(table) {
		return fmt.Errorf("bad table %q", table)
	}
	clause, args, err := whereClause(where)
	if err != nil {
		return err
	}
	return db.Exec("DELETE FROM `"+table+"` WHERE "+clause, args...).Error
}

// ObjectTarget is the lab object store as the importer uses it (*ObjectStore).
type ObjectTarget interface {
	Stat(ctx context.Context, bucket, key string) (int64, bool, error)
	Get(ctx context.Context, bucket, key string) ([]byte, error)
	Put(ctx context.Context, bucket, key string, data []byte) error
	Remove(ctx context.Context, bucket, key string) error
	ListKeys(ctx context.Context, bucket string) ([]string, error)
}

// Importer runs the lab write.
type Importer struct {
	cfg      ImportConfig
	manifest Manifest
	sum      string
	tables   map[string][]Row
	db       *gorm.DB
	sqlDB    *sql.DB
	qdrant   *Qdrant
	objects  ObjectTarget
	journal  *journal
	marker   string
	// plan
	phase1, phase2 []sqlRow
	// absent are rows the import does not create that must not exist
	// before it; they are not journaled, verified or rolled back.
	absent []sqlRow
	report map[string]any
}

func (c ImportConfig) log(format string, args ...any) {
	if c.Log != nil {
		c.Log(format, args...)
	}
}

// Import runs the import in the configured mode against the proven lab.
func Import(ctx context.Context, cfg ImportConfig) error {
	if cfg.Targets == nil {
		return errors.New("import: lab targets are required")
	}
	im, err := newImporter(cfg)
	if err != nil {
		return err
	}
	if err := im.connect(ctx); err != nil {
		return err
	}
	defer im.sqlDB.Close()
	return im.run(ctx)
}

// newImporter verifies the export directory and the confirmation.
func newImporter(cfg ImportConfig) (*Importer, error) {
	if cfg.UpsertBytes == 0 {
		cfg.UpsertBytes = 12 << 20
	}
	if cfg.StateDir == "" {
		cfg.StateDir = cfg.Dir
	}
	im := &Importer{cfg: cfg, tables: map[string][]Row{}, report: map[string]any{}}
	if err := im.loadExport(); err != nil {
		return nil, err
	}
	return im, nil
}

// run plans the rows and executes the mode. The lab clients are connected.
func (im *Importer) run(ctx context.Context) error {
	if err := im.plan(); err != nil {
		return err
	}
	path := filepath.Join(im.cfg.StateDir, journalName)
	open := func() (err error) {
		if im.journal, err = openJournal(path, im.cfg.Mode, im.sum); err == nil && im.journal.torn > 0 {
			im.cfg.log("journal %s: cut an unfinished final line (%d bytes)", path, im.journal.torn)
		}
		return err
	}
	switch im.cfg.Mode {
	case ModeRollback:
		if err := open(); err != nil {
			return err
		}
		defer im.journal.close()
		return im.rollback(ctx)
	case ModeImport:
		if err := im.assertAbsent(ctx); err != nil {
			return err
		}
	case ModeResume:
	default:
		return fmt.Errorf("import: unknown mode %q", im.cfg.Mode)
	}
	if err := open(); err != nil {
		return err
	}
	defer im.journal.close()
	if err := im.write(ctx); err != nil {
		return err
	}
	return im.writeReport()
}

// loadExport reads and verifies the export directory.
func (im *Importer) loadExport() error {
	data, err := os.ReadFile(filepath.Join(im.cfg.Dir, "manifest.json"))
	if err != nil {
		return err
	}
	sum := sha256.Sum256(data)
	im.sum = hex.EncodeToString(sum[:])
	if im.cfg.Confirm != im.sum {
		return fmt.Errorf("import: LAB_IMPORT_CONFIRM does not equal the manifest sha256 %s", im.sum)
	}
	if err := readJSON(filepath.Join(im.cfg.Dir, "manifest.json"), &im.manifest); err != nil {
		return err
	}
	if im.manifest.Format != ManifestFormat {
		return fmt.Errorf("import: manifest format %q, expected %q", im.manifest.Format, ManifestFormat)
	}
	if im.manifest.QdrantImage == "" || im.manifest.QdrantImage != im.cfg.QdrantImage {
		return fmt.Errorf("import: production Qdrant image %q and the lab's %q must be recorded and equal", im.manifest.QdrantImage, im.cfg.QdrantImage)
	}
	for rel, want := range im.manifest.Files {
		got, err := fileSHA256(filepath.Join(im.cfg.Dir, filepath.FromSlash(rel)))
		if err != nil {
			return err
		}
		if got != want {
			return fmt.Errorf("import: export file %s has sha256 %s, manifest says %s", rel, got, want)
		}
	}
	for _, client := range []string{"mysql", "qdrant", "minio"} {
		n, err := CheckLedgerFile(filepath.Join(im.cfg.Dir, "ledger", client+".jsonl"))
		if err != nil {
			return fmt.Errorf("import: %w", err)
		}
		if n != im.manifest.Ledgers[client] {
			return fmt.Errorf("import: ledger %s holds %d entries, the manifest %d", client, n, im.manifest.Ledgers[client])
		}
	}
	for table := range im.manifest.Tables {
		var rows []Row
		if err := readJSON(filepath.Join(im.cfg.Dir, "sql", table+".json"), &rows); err != nil {
			return err
		}
		im.tables[table] = rows
	}
	if err := checkCachedRows(im.tables, &im.manifest.Before); err != nil {
		return fmt.Errorf("import: the exported rows differ from snapshot_before: %w", err)
	}
	if err := compareSnapshots(&im.manifest.Before, &im.manifest.After); err != nil {
		return fmt.Errorf("import: snapshot_before and snapshot_after differ: %w", err)
	}
	if err := checkCopiedSources(&im.manifest.Before, im.manifest.Stores); err != nil {
		return fmt.Errorf("import: the copied visual-graph stores differ from snapshot_before: %w", err)
	}
	im.marker = "import_" + im.sum[:25]
	im.cfg.log("export %s verified: manifest %s, %d files", im.cfg.Dir, im.sum, len(im.manifest.Files))
	return nil
}

// connect proves the lab and opens the three clients.
func (im *Importer) connect(ctx context.Context) error {
	t := im.cfg.Targets
	local, err := LocalAddrs()
	if err != nil {
		return err
	}
	if err := t.Verify(local); err != nil {
		return err
	}
	password, err := readSecretFile(im.cfg.MySQLPasswordFile)
	if err != nil {
		return err
	}
	db, err := gorm.Open(gormmysql.New(gormmysql.Config{DSN: labDSN(t.MySQL, im.cfg.MySQLUser, password, t.Database)}),
		&gorm.Config{Logger: logger.Default.LogMode(logger.Silent)})
	if err != nil {
		return fmt.Errorf("lab mysql: %w", err)
	}
	im.db = db
	if im.sqlDB, err = db.DB(); err != nil {
		return err
	}
	if err := ProveMySQL(ctx, im.sqlDB, t); err != nil {
		return err
	}
	im.qdrant = NewQdrant("http://"+t.Qdrant.Alias+":6333", LabTransport(t.Qdrant))
	if _, _, err := im.qdrant.CollectionInfo(ctx, "labdata-proof"); err != nil {
		return fmt.Errorf("lab qdrant: %w", err)
	}
	objectsCfg := im.cfg.Objects
	objectsCfg.Endpoint = t.MinIO.Alias + ":9000"
	if im.objects, err = NewObjectStore(objectsCfg, LabTransport(t.MinIO)); err != nil {
		return err
	}
	if err := ProveTCP(ctx, t.MinIO, "9000"); err != nil {
		return err
	}
	if err := ProveTCP(ctx, t.API, "9380"); err != nil {
		return err
	}
	im.cfg.log("lab proven: mysql %s (%s), qdrant %s, minio %s, api %s", t.MySQL.IP, t.MySQL.Hostname, t.Qdrant.IP, t.MinIO.IP, t.API.IP)
	return nil
}

func (im *Importer) rows(table string) []Row { return im.tables[table] }

// runID is a fixed id per export and document, so a resumed import names the
// same rows as the run it continues.
func (im *Importer) runID(kind, docID string) string {
	sum := sha256.Sum256([]byte(im.sum + "/" + kind + "/" + docID))
	return hex.EncodeToString(sum[:16])
}

// checkVisionCollections refuses, before any write, a manifest whose vision
// collections are not the imported datasets' own: every dataset belongs to
// the tenant and has exactly one vision store, named for its
// vision_generation and present in Collections; every vision store names an
// imported dataset; and every vision collection of Collections is one of
// those names. The lab readers name a dataset's collection from its row, so
// any other name would be a collection the lab never reads, or none at all.
func (im *Importer) checkVisionCollections(tenantID string, kbs map[string]*entity.Knowledgebase) error {
	expected := map[string]bool{}
	for _, id := range sortedKeys(kbs) {
		kb := kbs[id]
		if kb.TenantID != tenantID {
			return fmt.Errorf("import: dataset %s has tenant_id %s, the export's tenant is %s", kb.ID, kb.TenantID, tenantID)
		}
		name, err := qdrant.VisionName(tenantID, kb.ID, int64(kb.VisionGeneration))
		if err != nil {
			return fmt.Errorf("import: dataset %s: %w", kb.ID, err)
		}
		var named []string
		for _, store := range im.manifest.Stores {
			if store.Store.Name == "vision" && store.Store.DatasetID == kb.ID {
				named = append(named, store.Store.Collection)
			}
		}
		if len(named) != 1 {
			return fmt.Errorf("import: dataset %s has %d vision stores in the manifest, expected 1", kb.ID, len(named))
		}
		if named[0] != name {
			return fmt.Errorf("import: manifest vision collection %s does not match dataset %s generation %d", named[0], kb.ID, kb.VisionGeneration)
		}
		if _, ok := im.manifest.Collections[name]; !ok {
			return fmt.Errorf("import: dataset %s vision collection %s is not in the manifest's collections", kb.ID, name)
		}
		expected[name] = true
	}
	for _, store := range im.manifest.Stores {
		if store.Store.Name == "vision" && kbs[store.Store.DatasetID] == nil {
			return fmt.Errorf("import: manifest vision store %s names dataset %s, which is not imported", store.Store.Collection, store.Store.DatasetID)
		}
	}
	for _, name := range sortedKeys(im.manifest.Collections) {
		if qdrant.IsVisionCollection(name) && !expected[name] {
			return fmt.Errorf("import: manifest collection %s is no selected dataset's vision collection", name)
		}
	}
	return nil
}

// plan builds every lab row from the export through the column maps.
func (im *Importer) plan() error {
	im.phase1, im.phase2, im.absent = nil, nil, nil
	add := func(phase *[]sqlRow, table string, where map[string]string, create func(tx *gorm.DB) error) {
		*phase = append(*phase, sqlRow{Table: table, Where: where, Create: create})
	}
	byID := func(id string) map[string]string { return map[string]string{"id": id} }
	one := func(table string) (Row, error) {
		rows := im.rows(table)
		if len(rows) != 1 {
			return nil, fmt.Errorf("import: table %s has %d rows, expected 1", table, len(rows))
		}
		return rows[0], nil
	}
	// Identity.
	userRow, err := one("user")
	if err != nil {
		return err
	}
	user, err := mapUser(userRow)
	if err != nil {
		return err
	}
	add(&im.phase1, "user", byID(user.ID), func(tx *gorm.DB) error { return tx.Create(user).Error })
	add(&im.phase1, "user", map[string]string{"email": LabEmail}, nil)
	tenantRow, err := one("tenant")
	if err != nil {
		return err
	}
	tenant, err := mapTenant(tenantRow)
	if err != nil {
		return err
	}
	if tenant.ID != user.ID || tenant.ID != im.manifest.Selection.TenantID {
		return fmt.Errorf("import: tenant %s, user %s and selection %s differ", tenant.ID, user.ID, im.manifest.Selection.TenantID)
	}
	add(&im.phase1, "tenant", byID(tenant.ID), func(tx *gorm.DB) error { return tx.Create(tenant).Error })
	utRow, err := one("user_tenant")
	if err != nil {
		return err
	}
	ut, err := mapUserTenant(utRow, im.cfg.Defaults)
	if err != nil {
		return err
	}
	add(&im.phase1, "user_tenant", byID(ut.ID), func(tx *gorm.DB) error { return tx.Create(ut).Error })
	// Models.
	providerRow, err := one("tenant_model_provider")
	if err != nil {
		return err
	}
	provider, err := mapProvider(providerRow)
	if err != nil {
		return err
	}
	add(&im.phase1, "tenant_model_provider", byID(provider.ID), func(tx *gorm.DB) error { return tx.Create(provider).Error })
	instanceRow, err := one("tenant_model_instance")
	if err != nil {
		return err
	}
	instance, err := mapInstance(instanceRow)
	if err != nil {
		return err
	}
	add(&im.phase1, "tenant_model_instance", byID(instance.ID), func(tx *gorm.DB) error { return tx.Create(instance).Error })
	for _, row := range im.rows("tenant_model") {
		model, err := mapTenantModel(row)
		if err != nil {
			return err
		}
		add(&im.phase1, "tenant_model", byID(model.ID), func(tx *gorm.DB) error { return tx.Create(model).Error })
	}
	// Datasets.
	docsByKB := map[string][]Row{}
	for _, row := range im.rows("document") {
		docsByKB[row.Val("kb_id")] = append(docsByKB[row.Val("kb_id")], row)
	}
	docs := map[string]*entity.Document{}
	kbs := map[string]*entity.Knowledgebase{}
	for _, kbRow := range im.rows("knowledgebase") {
		flat, err := flatParserConfig(kbRow, "knowledgebase")
		if err != nil {
			return err
		}
		counts := KBCounts{DocNum: int64(len(docsByKB[kbRow.Val("id")]))}
		var kbDocs []*entity.Document
		for _, docRow := range docsByKB[kbRow.Val("id")] {
			doc, err := mapDocument(docRow, im.manifest.ChunkCounts[docRow.Val("id")])
			if err != nil {
				return err
			}
			counts.ChunkNum += doc.ChunkNum
			counts.TokenNum += doc.TokenNum
			kbDocs = append(kbDocs, doc)
			docs[doc.ID] = doc
		}
		parserConfig, err := labKnowledgebaseParserConfig(canonicalParserID(kbRow.Val("parser_id")), ut.LLMID)
		if err != nil {
			return err
		}
		kb, err := mapKnowledgebase(kbRow, counts, parserConfig)
		if err != nil {
			return err
		}
		kbs[kb.ID] = kb
		settings := im.manifest.VisionSettings[kb.ID]
		if len(settings) == 0 {
			return fmt.Errorf("import: dataset %s has no vision settings in the manifest", kb.ID)
		}
		profile := &entity.ForkDatasetProfile{KbID: kb.ID, Profile: entity.ForkProfileV1, ParserConfig: entity.JSONMap(flat)}
		add(&im.phase1, "knowledgebase", byID(kb.ID), func(tx *gorm.DB) error { return tx.Create(kb).Error })
		add(&im.phase1, "fork_dataset_profile", map[string]string{"kb_id": kb.ID}, func(tx *gorm.DB) error {
			if err := dao.NewForkProfileDAO().Create(context.Background(), tx, profile); err != nil {
				return err
			}
			return dao.NewForkProfileDAO().SetVisionSettings(context.Background(), tx, kb.ID, settings)
		})
		for _, doc := range kbDocs {
			docFlat, err := flatParserConfig(im.rowByID("document", doc.ID), "document")
			if err != nil {
				return err
			}
			config := &entity.ForkDocumentConfig{DocID: doc.ID, KbID: kb.ID, ParserConfig: entity.JSONMap(docFlat)}
			add(&im.phase1, "document", byID(doc.ID), func(tx *gorm.DB) error { return tx.Create(doc).Error })
			add(&im.phase1, "fork_document_config", map[string]string{"doc_id": doc.ID}, func(tx *gorm.DB) error { return tx.Create(config).Error })
		}
	}
	if err := im.checkVisionCollections(tenant.ID, kbs); err != nil {
		return err
	}
	if len(docs) != len(im.manifest.Selection.AllDocIDs()) {
		return fmt.Errorf("import: %d document rows for %d selected documents", len(docs), len(im.manifest.Selection.AllDocIDs()))
	}
	// Files: folders first (parents before children), then the documents' files.
	files, mappings, folders, err := im.planFiles(docs, kbs, tenant.ID)
	if err != nil {
		return err
	}
	for _, f := range append(folders, files...) {
		add(&im.phase1, "file", byID(f.ID), func(tx *gorm.DB) error { return tx.Create(f).Error })
	}
	for _, f2d := range mappings {
		add(&im.phase1, "file2document", byID(f2d.ID), func(tx *gorm.DB) error { return tx.Create(f2d).Error })
	}
	settingRow, err := one("system_settings")
	if err != nil {
		return err
	}
	setting, err := mapSystemSetting(settingRow)
	if err != nil {
		return err
	}
	add(&im.phase1, "system_settings", map[string]string{"name": setting.Name}, func(tx *gorm.DB) error { return tx.Create(setting).Error })
	// Phase 2: the finished-parse records and the inventory, written last.
	now := time.Now()
	message := fmt.Sprintf("copied from production export %s", im.sum[:16])
	for _, docID := range sortedKeys(docs) {
		doc := docs[docID]
		record := finishedParse(doc, kbs[doc.KbID], im.runID("ingestion_task", doc.ID), im.runID("pipeline_operation_log", doc.ID), message, now)
		// The rows are named by their own ids, so rollback after a lab
		// re-parse leaves the newer run's task, log and events alone. Any
		// task or log of the document blocks an import (absent).
		im.absent = append(im.absent, sqlRow{Table: "ingestion_task", Where: map[string]string{"document_id": doc.ID}},
			sqlRow{Table: "pipeline_operation_log", Where: map[string]string{"document_id": doc.ID}})
		add(&im.phase2, "ingestion_task", byID(record.Task.ID), func(tx *gorm.DB) error {
			if err := tx.Create(record.Log).Error; err != nil {
				return err
			}
			if err := tx.Create(record.Task).Error; err != nil {
				return err
			}
			for _, event := range record.Events {
				if err := tx.Model(&entity.IngestionTaskLog{}).Create(event).Error; err != nil {
					return err
				}
			}
			return nil
		})
		add(&im.phase2, "pipeline_operation_log", byID(record.Log.ID), nil)
		add(&im.phase2, "ingestion_task_log", map[string]string{"task_id": record.Task.ID}, nil)
	}
	for _, obj := range im.manifest.Objects {
		if obj.Kind != "image" {
			continue
		}
		row := &entity.ForkObjectInventory{DocID: obj.DocID, Bucket: obj.Bucket, Key: obj.Key, KbID: obj.Bucket, TaskID: im.marker}
		add(&im.phase2, "fork_object_inventory", map[string]string{"doc_id": obj.DocID, "bucket": obj.Bucket, "object_key": obj.Key},
			func(tx *gorm.DB) error { return tx.Create(row).Error })
	}
	im.report["rows_phase1"], im.report["rows_phase2"] = len(im.phase1), len(im.phase2)
	return nil
}

// planFiles maps the exported File and file2document rows. A dataset File the
// document was not created for (the document is newer than the File: a link
// to another dataset's file) is not written: the document gets its own File
// row in its dataset's folder, in the shape an upload writes, and its mapping
// names that row. Only the folders above a written File are written; a
// missing dataset folder (or .knowledgebase folder) is planned under the
// tenant's root. It returns the Files, the mappings and the folders,
// parents first.
func (im *Importer) planFiles(docs map[string]*entity.Document, kbs map[string]*entity.Knowledgebase, tenantID string) (files []*entity.File, mappings []*entity.File2Document, folders []*entity.File, err error) {
	exported := map[string]*entity.File{}
	var exportedFolders []*entity.File
	for _, row := range im.rows("file") {
		f, err := mapFile(row)
		if err != nil {
			return nil, nil, nil, err
		}
		exported[f.ID] = f
		if f.Type == "folder" {
			exportedFolders = append(exportedFolders, f)
		}
	}
	planned := map[string]*entity.File{}
	child := func(parentID, name string) *entity.File {
		for _, f := range exportedFolders {
			if f.ParentID == parentID && f.ID != parentID && f.Name == name && f.TenantID == tenantID {
				return f
			}
		}
		for _, f := range planned {
			if f.ParentID == parentID && f.Name == name {
				return f
			}
		}
		return nil
	}
	newFolder := func(id, parentID, name string) *entity.File {
		location := ""
		f := &entity.File{ID: id, ParentID: parentID, UserID: tenantID, TenantID: tenantID, CreatedBy: tenantID, Name: name,
			Type: "folder", Location: &location, SourceType: string(entity.FileSourceKnowledgebase)}
		planned[id] = f
		return f
	}
	datasetFolder := func(kb *entity.Knowledgebase) (*entity.File, error) {
		var root *entity.File
		for _, f := range exportedFolders {
			if f.ParentID == f.ID && f.TenantID == tenantID {
				root = f
			}
		}
		if root == nil {
			return nil, fmt.Errorf("import: no root folder of tenant %s for the folder of dataset %s", tenantID, kb.ID)
		}
		kbRoot := child(root.ID, dao.DatasetFolderName)
		if kbRoot == nil {
			kbRoot = newFolder(im.runID("folder", dao.DatasetFolderName), root.ID, dao.DatasetFolderName)
		}
		folder := child(kbRoot.ID, kb.Name)
		if folder == nil {
			folder = newFolder(im.runID("folder", kb.ID), kbRoot.ID, kb.Name)
		}
		return folder, nil
	}
	written := map[string]bool{}
	for _, row := range im.rows("file2document") {
		f2d, err := mapFile2Document(row)
		if err != nil {
			return nil, nil, nil, err
		}
		file, doc := exported[deref(f2d.FileID)], docs[deref(f2d.DocumentID)]
		if file != nil && doc != nil && file.SourceType == string(entity.FileSourceKnowledgebase) && !createdFor(doc, file) {
			kb := kbs[doc.KbID]
			if kb == nil {
				return nil, nil, nil, fmt.Errorf("import: document %s of dataset %s, not imported", doc.ID, doc.KbID)
			}
			folder, err := datasetFolder(kb)
			if err != nil {
				return nil, nil, nil, err
			}
			own := dao.DatasetDocumentFile(im.runID("file", doc.ID), doc, folder.ID, kb.TenantID)
			files = append(files, own)
			docID := doc.ID
			f2d = &entity.File2Document{ID: im.runID("file2document", doc.ID), FileID: &own.ID, DocumentID: &docID}
		} else if file != nil {
			written[file.ID] = true
		}
		mappings = append(mappings, f2d)
	}
	needed := map[string]bool{}
	var mark func(id string)
	mark = func(id string) {
		f := exported[id]
		if f == nil {
			f = planned[id]
		}
		if f == nil || needed[id] {
			return
		}
		needed[id] = true
		mark(f.ParentID)
	}
	for _, row := range im.rows("file") {
		f := exported[row.Val("id")]
		if f.Type == "folder" {
			continue
		}
		if written[f.ID] {
			files = append(files, f)
			mark(f.ParentID)
		}
	}
	for _, f := range files {
		mark(f.ParentID)
	}
	var kept []*entity.File
	for _, f := range exportedFolders {
		if needed[f.ID] {
			kept = append(kept, f)
		}
	}
	for _, id := range sortedKeys(planned) {
		kept = append(kept, planned[id])
	}
	folders, err = orderFolders(kept, tenantID)
	if err != nil {
		return nil, nil, nil, err
	}
	return files, mappings, folders, nil
}

// createdFor reports whether the document was created no later than the File
// (every writer inserts a document before its File row).
func createdFor(doc *entity.Document, file *entity.File) bool {
	return doc.CreateTime != nil && file.CreateTime != nil && *doc.CreateTime <= *file.CreateTime
}

func deref(p *string) string {
	if p == nil {
		return ""
	}
	return *p
}

func (im *Importer) rowByID(table, id string) Row {
	for _, row := range im.tables[table] {
		if row.Val("id") == id {
			return row
		}
	}
	return nil
}

// orderFolders asserts the root (parent_id = id, the tenant's) and returns
// the folders parents-first.
func orderFolders(folders []*entity.File, tenantID string) ([]*entity.File, error) {
	byID := map[string]*entity.File{}
	for _, f := range folders {
		byID[f.ID] = f
	}
	var ordered []*entity.File
	placed := map[string]bool{}
	for len(ordered) < len(folders) {
		progress := false
		for _, f := range folders {
			if placed[f.ID] {
				continue
			}
			if f.ParentID == f.ID {
				if f.TenantID != tenantID || f.Name != "/" {
					return nil, fmt.Errorf("import: root folder %s is not the tenant's root", f.ID)
				}
			} else if _, ok := byID[f.ParentID]; !ok || !placed[f.ParentID] {
				if !ok {
					return nil, fmt.Errorf("import: folder %s parent %s is not exported", f.ID, f.ParentID)
				}
				continue
			}
			ordered = append(ordered, f)
			placed[f.ID] = true
			progress = true
		}
		if !progress {
			return nil, errors.New("import: folder tree has a cycle")
		}
	}
	return ordered, nil
}

// assertAbsent refuses the import when any target exists in the lab: a
// planned row, a collection, or any object under a dataset's bucket.
func (im *Importer) assertAbsent(ctx context.Context) error {
	var present []string
	for _, row := range append(append(append([]sqlRow{}, im.phase1...), im.phase2...), im.absent...) {
		n, err := countRows(im.db, row.Table, row.Where)
		if err != nil {
			return err
		}
		if n > 0 {
			present = append(present, row.key())
		}
	}
	for _, collection := range sortedKeys(im.manifest.Collections) {
		_, exists, err := im.qdrant.CollectionInfo(ctx, collection)
		if err != nil {
			return err
		}
		if exists {
			present = append(present, "collection "+collection)
		}
	}
	for _, d := range im.manifest.Selection.Datasets {
		keys, err := im.objects.ListKeys(ctx, d.ID)
		if err != nil {
			return err
		}
		if len(keys) > 0 {
			present = append(present, fmt.Sprintf("bucket %s (%d objects)", d.ID, len(keys)))
		}
	}
	if len(present) > 0 {
		if len(present) > 20 {
			present = append(present[:20], fmt.Sprintf("... %d more", len(present)-20))
		}
		return fmt.Errorf("import: targets exist in the lab: %s", strings.Join(present, "; "))
	}
	im.cfg.log("absence asserted: %d rows, %d collections, %d buckets", len(im.phase1)+len(im.phase2)+len(im.absent), len(im.manifest.Collections), len(im.manifest.Selection.Datasets))
	return nil
}

// write copies objects, then points, then the SQL rows, verifies, and writes
// the finished-parse records and the inventory last. Every step is journaled
// before and after; a resumed run skips what the journal says is done after
// checking it is there.
func (im *Importer) write(ctx context.Context) error {
	if err := im.writeObjects(ctx); err != nil {
		return err
	}
	infos := map[string]map[string]any{}
	for _, collection := range sortedKeys(im.manifest.Collections) {
		var info map[string]any
		if err := readJSON(filepath.Join(im.cfg.Dir, filepath.FromSlash(im.manifest.Collections[collection])), &info); err != nil {
			return err
		}
		infos[collection] = info
		if err := im.writeCollection(ctx, collection, info); err != nil {
			return err
		}
	}
	for _, store := range im.manifest.Stores {
		for _, file := range store.Files {
			if im.journal.isDone("batch", file) {
				continue
			}
			points, err := ReadBatch(filepath.Join(im.cfg.Dir, filepath.FromSlash(file)))
			if err != nil {
				return err
			}
			if err := im.journal.write(journalEntry{Kind: "batch", Key: file, State: "begin"}); err != nil {
				return err
			}
			if err := im.upsert(ctx, store.Store.Collection, points); err != nil {
				return fmt.Errorf("import: %s: %w", file, err)
			}
			if err := im.journal.write(journalEntry{Kind: "batch", Key: file, State: "done"}); err != nil {
				return err
			}
		}
		im.cfg.log("store %s/%s: %d batches upserted", store.Store.Name, store.Store.DatasetID, len(store.Files))
	}
	if err := im.writeSQL("phase1", im.phase1); err != nil {
		return err
	}
	if err := im.verify(ctx, infos); err != nil {
		return err
	}
	return im.writeSQL("phase2", im.phase2)
}

func (im *Importer) writeObjects(ctx context.Context) error {
	objects := im.manifest.Objects
	for start := 0; start < len(objects); start += objectGroup {
		group := objects[start:min(start+objectGroup, len(objects))]
		key := fmt.Sprintf("%06d", start/objectGroup)
		keys := make([]string, len(group))
		for i, obj := range group {
			keys[i] = obj.Bucket + "/" + obj.Key
		}
		if im.journal.isDone("objects", key) {
			for _, obj := range group {
				if _, exists, err := im.objects.Stat(ctx, obj.Bucket, obj.Key); err != nil || !exists {
					return fmt.Errorf("import: journaled object %s/%s is absent (%v)", obj.Bucket, obj.Key, err)
				}
			}
			continue
		}
		// On resume, a group the journal never began gets the absence check
		// the first run made (assertAbsent, every dataset bucket empty): none
		// of its keys may exist, or resume would overwrite an object this
		// import did not write and rollback would delete it.
		if im.cfg.Mode == ModeResume && !im.journal.began("objects", key) {
			for _, obj := range group {
				if _, exists, err := im.objects.Stat(ctx, obj.Bucket, obj.Key); err != nil {
					return err
				} else if exists {
					return fmt.Errorf("import: object %s/%s exists and this import did not write it", obj.Bucket, obj.Key)
				}
			}
		}
		if err := im.journal.write(journalEntry{Kind: "objects", Key: key, State: "begin", Keys: keys}); err != nil {
			return err
		}
		for _, obj := range group {
			data, err := os.ReadFile(filepath.Join(im.cfg.Dir, filepath.FromSlash(obj.File)))
			if err != nil {
				return err
			}
			if err := im.objects.Put(ctx, obj.Bucket, obj.Key, data); err != nil {
				return err
			}
		}
		if err := im.journal.write(journalEntry{Kind: "objects", Key: key, State: "done"}); err != nil {
			return err
		}
		im.cfg.log("objects: %d/%d", start+len(group), len(objects))
	}
	return nil
}

// writeCollection creates a collection with production's config and payload
// indexes and checks the result. A collection the journal began but did not
// finish (a crash between create and done) is completed; a collection that
// exists without a journal entry is not this import's and is refused.
func (im *Importer) writeCollection(ctx context.Context, collection string, info map[string]any) error {
	live, exists, err := im.qdrant.CollectionInfo(ctx, collection)
	if err != nil {
		return err
	}
	if im.journal.isDone("collection", collection) {
		if !exists {
			return fmt.Errorf("import: journaled collection %s is absent", collection)
		}
		return nil
	}
	if exists && !im.journal.began("collection", collection) {
		return fmt.Errorf("import: collection %s exists and this import did not create it", collection)
	}
	if !im.journal.began("collection", collection) {
		if err := im.journal.write(journalEntry{Kind: "collection", Key: collection, State: "begin"}); err != nil {
			return err
		}
	}
	if !exists {
		body, err := collectionCreateBody(info)
		if err != nil {
			return fmt.Errorf("import: collection %s: %w", collection, err)
		}
		if err := im.qdrant.CreateCollection(ctx, collection, body); err != nil {
			return err
		}
		if live, _, err = im.qdrant.CollectionInfo(ctx, collection); err != nil {
			return err
		}
	}
	schema, _ := live["payload_schema"].(map[string]any)
	created := 0
	for _, index := range payloadIndexes(info) {
		if _, has := schema[index[0].(string)]; has {
			continue
		}
		if err := im.qdrant.CreateIndex(ctx, collection, index[0].(string), index[1]); err != nil {
			return err
		}
		created++
	}
	if live, _, err = im.qdrant.CollectionInfo(ctx, collection); err != nil {
		return err
	}
	if err := sameCollection(live, info); err != nil {
		return fmt.Errorf("import: collection %s: %w", collection, err)
	}
	if err := im.journal.write(journalEntry{Kind: "collection", Key: collection, State: "done"}); err != nil {
		return err
	}
	im.cfg.log("collection %s ready (%d payload indexes created)", collection, created)
	return nil
}

// sameCollection compares a lab collection with production's: vector and
// collection params, and the payload schema without its point counters.
func sameCollection(live, production map[string]any) error {
	if !reflect.DeepEqual(collectionParams(live), collectionParams(production)) {
		return errors.New("params differ from production's")
	}
	if !reflect.DeepEqual(payloadSchemaShape(live), payloadSchemaShape(production)) {
		return errors.New("payload schema differs from production's")
	}
	return nil
}

// upsert sends points in requests bounded by UpsertBytes.
func (im *Importer) upsert(ctx context.Context, collection string, points []Point) error {
	var batch []Point
	size := 0
	flush := func() error {
		if len(batch) == 0 {
			return nil
		}
		if err := im.qdrant.Upsert(ctx, collection, batch); err != nil {
			return err
		}
		batch, size = batch[:0], 0
		return nil
	}
	for _, p := range points {
		n := len(p.upsertJSON())
		if size+n > im.cfg.UpsertBytes && len(batch) > 0 {
			if err := flush(); err != nil {
				return err
			}
		}
		batch = append(batch, p)
		size += n
	}
	return flush()
}

func journalRows(rows []sqlRow) []journalRow {
	out := make([]journalRow, len(rows))
	for i, row := range rows {
		out[i] = journalRow{Table: row.Table, Where: row.Where}
	}
	return out
}

// presentRows counts how many of the rows exist.
func (im *Importer) presentRows(rows []sqlRow) (int, error) {
	present := 0
	for _, row := range rows {
		n, err := countRows(im.db, row.Table, row.Where)
		if err != nil {
			return 0, err
		}
		if n > 0 {
			present++
		}
	}
	return present, nil
}

// writeSQL creates one phase's rows in one transaction. On resume, a phase the
// journal finished must be fully present; a phase it began is either fully
// present (the commit landed, the done entry did not) or fully absent.
func (im *Importer) writeSQL(phase string, rows []sqlRow) error {
	if im.journal.isDone("sql", phase) || im.journal.began("sql", phase) {
		present, err := im.presentRows(rows)
		if err != nil {
			return err
		}
		switch {
		case present == len(rows) && im.journal.isDone("sql", phase):
			return nil
		case present == len(rows):
			return im.journal.write(journalEntry{Kind: "sql", Key: phase, State: "done"})
		case im.journal.isDone("sql", phase):
			return fmt.Errorf("import: journaled %s: %d of %d rows present", phase, present, len(rows))
		case present > 0:
			return fmt.Errorf("import: %s was begun and %d of %d rows are present; roll back", phase, present, len(rows))
		}
	} else if err := im.journal.write(journalEntry{Kind: "sql", Key: phase, State: "begin", Rows: journalRows(rows)}); err != nil {
		return err
	}
	err := im.db.Transaction(func(tx *gorm.DB) error {
		for _, row := range rows {
			if row.Create == nil {
				continue
			}
			if err := row.Create(tx); err != nil {
				return fmt.Errorf("%s: %w", row.key(), err)
			}
		}
		return nil
	})
	if err != nil {
		return fmt.Errorf("import: %s: %w", phase, err)
	}
	im.cfg.log("%s: %d SQL rows committed", phase, len(rows))
	return im.journal.write(journalEntry{Kind: "sql", Key: phase, State: "done"})
}

// verify compares the lab with the manifest: counts per store, a full
// read-back digest per collection equal to the export files' and to the
// manifest's, collection params and payload schema, every object's sha256 and
// every phase-1 row.
func (im *Importer) verify(ctx context.Context, infos map[string]map[string]any) error {
	expected := map[string]*Digester{}
	for _, store := range im.manifest.Stores {
		count, err := im.qdrant.Count(ctx, store.Store.Collection, store.Store.Filter)
		if err != nil {
			return err
		}
		if count != store.Count {
			return fmt.Errorf("verify: %s/%s counts %d in the lab, manifest %d", store.Store.Name, store.Store.DatasetID, count, store.Count)
		}
		if expected[store.Store.Collection] == nil {
			expected[store.Store.Collection] = NewDigester()
		}
		for _, file := range store.Files {
			points, err := ReadBatch(filepath.Join(im.cfg.Dir, filepath.FromSlash(file)))
			if err != nil {
				return err
			}
			for _, p := range points {
				if err := expected[store.Store.Collection].Add(p); err != nil {
					return err
				}
			}
		}
	}
	digests := map[string]string{}
	for _, collection := range sortedKeys(expected) {
		if want := im.manifest.Digests[collection]; want != expected[collection].Sum() {
			return fmt.Errorf("verify: collection %s: export files digest %s, manifest %s", collection, expected[collection].Sum(), want)
		}
		live, exists, err := im.qdrant.CollectionInfo(ctx, collection)
		if err != nil || !exists {
			return fmt.Errorf("verify: collection %s: absent (%v)", collection, err)
		}
		if err := sameCollection(live, infos[collection]); err != nil {
			return fmt.Errorf("verify: collection %s: %w", collection, err)
		}
		pageSize := 256
		if qdrant.IsVisionCollection(collection) {
			pageSize = 32
		}
		actual := NewDigester()
		var offset any
		for {
			page, err := im.qdrant.Scroll(ctx, collection, nil, pageSize, offset, true)
			if err != nil {
				return err
			}
			for _, p := range page.Points {
				if err := actual.Add(p); err != nil {
					return err
				}
			}
			if page.Next == nil {
				break
			}
			offset = page.Next
		}
		if actual.Count() != expected[collection].Count() || actual.Sum() != expected[collection].Sum() {
			return fmt.Errorf("verify: collection %s digest %s over %d points, export %s over %d", collection, actual.Sum(), actual.Count(), expected[collection].Sum(), expected[collection].Count())
		}
		digests[collection] = actual.Sum()
		im.cfg.log("verify: collection %s: %d points, digest %s", collection, actual.Count(), actual.Sum())
	}
	for _, obj := range im.manifest.Objects {
		data, err := im.objects.Get(ctx, obj.Bucket, obj.Key)
		if err != nil {
			return err
		}
		sum := sha256.Sum256(data)
		if hex.EncodeToString(sum[:]) != obj.SHA256 {
			return fmt.Errorf("verify: object %s/%s sha256 differs", obj.Bucket, obj.Key)
		}
	}
	im.cfg.log("verify: %d objects match", len(im.manifest.Objects))
	for _, row := range im.phase1 {
		n, err := countRows(im.db, row.Table, row.Where)
		if err != nil {
			return err
		}
		if n != 1 {
			return fmt.Errorf("verify: %s: %d rows", row.key(), n)
		}
	}
	im.report["digests"], im.report["objects"] = digests, len(im.manifest.Objects)
	return nil
}

// rollback deletes exactly what the journal recorded as begun, last write
// first: SQL rows, collections (their points with them) and objects. It
// refuses, before any delete, when the lab has work of its own on the
// imported tenant (assertNoLabWork).
func (im *Importer) rollback(ctx context.Context) error {
	if err := im.assertNoLabWork(); err != nil {
		return err
	}
	entries := im.journal.all
	var failures []string
	undone := 0
	for i := len(entries) - 1; i >= 0; i-- {
		e := entries[i]
		if e.State != "begin" {
			continue
		}
		switch e.Kind {
		case "objects":
			for _, k := range e.Keys {
				bucket, key, _ := strings.Cut(k, "/")
				if err := im.objects.Remove(ctx, bucket, key); err != nil {
					failures = append(failures, fmt.Sprintf("object %s: %v", k, err))
				}
			}
		case "collection":
			if err := im.qdrant.DeleteCollection(ctx, e.Key); err != nil {
				failures = append(failures, fmt.Sprintf("collection %s: %v", e.Key, err))
			}
		case "batch":
			// The points live in a journaled collection; deleting it removes them.
		case "sql":
			for r := len(e.Rows) - 1; r >= 0; r-- {
				if err := deleteRows(im.db, e.Rows[r].Table, e.Rows[r].Where); err != nil {
					failures = append(failures, fmt.Sprintf("%s %v: %v", e.Rows[r].Table, e.Rows[r].Where, err))
				}
			}
		}
		undone++
	}
	if len(failures) > 0 {
		return fmt.Errorf("rollback: %d failures: %s", len(failures), strings.Join(failures, "; "))
	}
	if err := im.journal.write(journalEntry{Kind: "rollback", Key: "all", State: "done"}); err != nil {
		return err
	}
	im.cfg.log("rollback: %d journaled writes undone", undone)
	return nil
}

// assertNoLabWork refuses rollback when the lab has changed the imported data
// since the import: a task or run log of an imported document that is not the
// import's own (a re-parse), a sidecar task row on an imported dataset (a
// visual-graph build, doc_id = kb id) or document (a purge), a document in an imported dataset or a dataset of
// the imported tenant that the import did not create. Rollback deletes the
// documents, datasets, objects and the tenant-wide collections ragflow_<tenant>
// and ragflow_doc_meta_<tenant>, so it would orphan that work, delete its
// points under a running worker, and leave rows that block a re-import.
func (im *Importer) assertNoLabWork() error {
	sel := im.manifest.Selection
	docs := sel.AllDocIDs()
	kbs := make([]string, len(sel.Datasets))
	for i, d := range sel.Datasets {
		kbs[i] = d.ID
	}
	ownTasks := make([]string, len(docs))
	ownLogs := make([]string, len(docs))
	for i, doc := range docs {
		ownTasks[i] = im.runID("ingestion_task", doc)
		ownLogs[i] = im.runID("pipeline_operation_log", doc)
	}
	checks := []struct {
		what, table, where string
		args               []any
	}{
		{"tasks of imported documents the import did not write (a lab re-parse)", "ingestion_task", "document_id IN ? AND id NOT IN ?", []any{docs, ownTasks}},
		{"run logs of imported documents the import did not write (a lab re-parse)", "pipeline_operation_log", "document_id IN ? AND id NOT IN ?", []any{docs, ownLogs}},
		{"sidecar tasks of imported datasets or documents (a visual-graph build or a purge; the import writes none)", "task", "doc_id IN ? OR doc_id IN ?", []any{kbs, docs}},
		{"documents in imported datasets the import did not create", "document", "kb_id IN ? AND id NOT IN ?", []any{kbs, docs}},
		{"datasets of the imported tenant the import did not create", "knowledgebase", "tenant_id = ? AND id NOT IN ?", []any{sel.TenantID, kbs}},
	}
	var found []string
	for _, c := range checks {
		var ids []string
		if err := im.db.Table(c.table).Where(c.where, c.args...).Order("id").Pluck("id", &ids).Error; err != nil {
			return fmt.Errorf("rollback: check %s: %w", c.table, err)
		}
		if len(ids) > 0 {
			if len(ids) > 10 {
				ids = append(ids[:10], fmt.Sprintf("... %d more", len(ids)-10))
			}
			found = append(found, fmt.Sprintf("%s: %s %s", c.what, c.table, strings.Join(ids, ", ")))
		}
	}
	if len(found) == 0 {
		return nil
	}
	return fmt.Errorf("rollback refused, nothing was deleted: the lab changed since the import: %s. "+
		"Rollback would delete the documents, datasets, objects and the collections %s and %s this work depends on. "+
		"Recover by hand: stop any running task, delete that lab work (the datasets and documents through the lab UI or API; "+
		"the listed tasks, their ingestion_task_log events, the listed sidecar task rows and the listed run logs in MySQL), then run rollback again; "+
		"or restore the lab from the step-2 backup",
		strings.Join(found, "; "), textCollection(sel.TenantID), docMetaCollection(sel.TenantID))
}

func (im *Importer) writeReport() error {
	im.report["manifest_sha256"] = im.sum
	im.report["marker"] = im.marker
	im.report["mode"] = im.cfg.Mode
	im.report["at"] = time.Now().UTC()
	im.report["notes"] = []string{
		"G8: copied visual-graph rows carry source_id but no doc_id; nothing in the lab rebuilds or purges them. A re-parse with delete of a copied TCM document purges its points and inventoried images (forkGuard.Purge, document_parse.go) before the sidecar plan refuses visual_graph (canonical_plan.py), so the document is left without points and its graph rows stale. Rollback does not recover this: it refuses while the re-parse's task and run log exist. Recover by restoring the lab from the step-2 backup, or by hand (stop the run; delete its task, events and run log; rollback; remove the objects the re-parse wrote, which rollback does not know and which block a re-import; re-import). Do not re-parse copied TCM documents",
		"identity: user.password and access_token are NULL; set the password through the lab admin API (PUT /api/v1/admin/users/<email>/password, RSA-encrypted), log in, create a token",
	}
	return writeJSON(filepath.Join(im.cfg.StateDir, "import_report.json"), im.report)
}
