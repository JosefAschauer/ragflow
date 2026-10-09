package labdata

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"time"
)

// ExportConfig is everything the export needs; secrets are file paths.
type ExportConfig struct {
	Dir                 string
	TenantID            string
	DatasetNames        []string
	VisualGraphDatasets []string
	MySQLAddr           string
	MySQLUser           string
	MySQLPasswordFile   string
	MySQLDatabase       string
	QdrantURL           string
	Objects             ObjectConfig
	// Pause is the wait between scroll pages and between object reads.
	Pause time.Duration
	// QdrantImage is production's Qdrant image id as the main session read it
	// with docker inspect; recorded verbatim for the import to compare.
	QdrantImage string
	Log         func(format string, args ...any)
}

// DocState is one document's consistency state (plan v2.1 G2).
type DocState struct {
	Run        string `json:"run"`
	Progress   string `json:"progress"`
	ChunkNum   string `json:"chunk_num"`
	UpdateTime string `json:"update_time"`
}

// Snapshot is the consistency snapshot taken before and after the export.
type Snapshot struct {
	At          time.Time           `json:"at"`
	Documents   map[string]DocState `json:"documents"`
	Datasets    map[string]string   `json:"datasets_update_time"`
	Counts      map[string]int64    `json:"counts"`
	ActiveTasks int64               `json:"active_tasks"`
}

// StoreResult is one exported store.
type StoreResult struct {
	Store    Store    `json:"store"`
	Count    int64    `json:"count"`
	Files    []string `json:"files"`
	Digest   string   `json:"digest"`
	Vectors  string   `json:"vectors"`
	Pages    int      `json:"pages"`
	WithDoc  int64    `json:"points_with_doc_id"`
	Duration string   `json:"duration"`
}

// ObjectRecord is one exported object.
type ObjectRecord struct {
	ObjectRef
	Size   int64  `json:"size"`
	SHA256 string `json:"sha256"`
	File   string `json:"file"`
}

// Manifest is the export's record: what was selected, the consistency
// snapshots, every table, store and object, and sha256 per file.
type Manifest struct {
	Format      string            `json:"format"`
	CreatedAt   time.Time         `json:"created_at"`
	Selection   Selection         `json:"selection"`
	QdrantImage string            `json:"qdrant_image,omitempty"`
	Before      Snapshot          `json:"snapshot_before"`
	After       Snapshot          `json:"snapshot_after"`
	Tables      map[string]int    `json:"tables"`
	Stores      []StoreResult     `json:"stores"`
	Collections map[string]string `json:"collections"`
	// Digests is the G4 digest of every exported point per collection (all
	// stores of a collection together; a point selected twice fails).
	Digests        map[string]string            `json:"digests"`
	VisionSettings map[string]map[string]string `json:"vision_settings"`
	ChunkCounts    map[string]int64             `json:"chunk_counts"`
	Objects        []ObjectRecord               `json:"objects"`
	Ledgers        map[string]int               `json:"ledgers"`
	ColumnMaps     map[string]string            `json:"column_maps"`
	Files          map[string]string            `json:"files"`
}

// ManifestFormat names the export layout this package writes and reads.
const ManifestFormat = "labdata-export-1"

// Exporter runs the production read.
type Exporter struct {
	cfg      ExportConfig
	ledgers  map[string]*Ledger
	mysql    *ProdMySQL
	qdrant   *Qdrant
	objects  *ObjectStore
	manifest Manifest
	tables   map[string][]Row
	digests  map[string]*Digester
	refs     map[[2]string]ObjectRef
}

func (c ExportConfig) log(format string, args ...any) {
	if c.Log != nil {
		c.Log(format, args...)
	}
}

// Export runs the whole export and returns the manifest's sha256.
func Export(ctx context.Context, cfg ExportConfig) (string, error) {
	if cfg.Pause == 0 {
		cfg.Pause = 250 * time.Millisecond
	}
	if cfg.Dir == "" || cfg.TenantID == "" || len(cfg.DatasetNames) == 0 {
		return "", errors.New("export: dir, tenant and dataset names are required")
	}
	if entries, err := os.ReadDir(cfg.Dir); err == nil && len(entries) > 0 {
		return "", fmt.Errorf("export: %s is not empty", cfg.Dir)
	}
	for _, sub := range []string{"ledger", "sql", "qdrant", "objects"} {
		if err := os.MkdirAll(filepath.Join(cfg.Dir, sub), 0o755); err != nil {
			return "", err
		}
	}
	e := newExporter(cfg)
	for _, client := range []string{"mysql", "qdrant", "minio"} {
		l, err := OpenLedger(filepath.Join(cfg.Dir, "ledger", client+".jsonl"))
		if err != nil {
			return "", err
		}
		e.ledgers[client] = l
	}
	var err error
	if e.mysql, err = OpenProdMySQL(ctx, cfg.MySQLAddr, cfg.MySQLUser, cfg.MySQLPasswordFile, cfg.MySQLDatabase, e.ledgers["mysql"]); err != nil {
		return "", err
	}
	defer e.mysql.Close()
	e.qdrant = NewProdQdrant(cfg.QdrantURL, e.ledgers["qdrant"])
	if e.objects, err = NewProdObjectStore(cfg.Objects, e.ledgers["minio"]); err != nil {
		return "", err
	}
	if err := e.run(ctx); err != nil {
		return "", err
	}
	return e.finish()
}

func newExporter(cfg ExportConfig) *Exporter {
	return &Exporter{cfg: cfg, ledgers: map[string]*Ledger{}, tables: map[string][]Row{},
		digests: map[string]*Digester{}, refs: map[[2]string]ObjectRef{},
		manifest: Manifest{Format: ManifestFormat, CreatedAt: time.Now().UTC(), QdrantImage: cfg.QdrantImage, Tables: map[string]int{},
			Collections: map[string]string{}, Digests: map[string]string{}, VisionSettings: map[string]map[string]string{},
			ChunkCounts: map[string]int64{}, Ledgers: map[string]int{}, ColumnMaps: ColumnMaps, Files: map[string]string{}}}
}

func (e *Exporter) run(ctx context.Context) error {
	if err := e.selectScope(ctx); err != nil {
		return err
	}
	before, err := e.snapshot(ctx)
	if err != nil {
		return fmt.Errorf("snapshot before: %w", err)
	}
	if before.ActiveTasks > 0 {
		return fmt.Errorf("export: %d task rows of the selected datasets are in flight (0 <= progress < 1, updated in the last hour)", before.ActiveTasks)
	}
	e.manifest.Before = *before
	if err := checkCachedRows(e.tables, before); err != nil {
		return fmt.Errorf("export: production changed between the selection and the snapshot: %w", err)
	}
	if err := e.exportTables(ctx); err != nil {
		return err
	}
	if err := e.exportStores(ctx); err != nil {
		return err
	}
	if err := e.exportObjects(ctx); err != nil {
		return err
	}
	after, err := e.snapshot(ctx)
	if err != nil {
		return fmt.Errorf("snapshot after: %w", err)
	}
	e.manifest.After = *after
	if after.ActiveTasks > 0 {
		return fmt.Errorf("export: %d task rows of the selected datasets became active during the export", after.ActiveTasks)
	}
	if err := compareSnapshots(before, after); err != nil {
		return fmt.Errorf("export: production changed during the export: %w", err)
	}
	return nil
}

// selectScope reads the datasets and their parsed documents.
func (e *Exporter) selectScope(ctx context.Context) error {
	names := make([]string, len(e.cfg.DatasetNames))
	for i, n := range e.cfg.DatasetNames {
		names[i] = sqlString(n)
	}
	kbs, err := e.mysql.Select(ctx, fmt.Sprintf("SELECT * FROM knowledgebase WHERE tenant_id = %s AND name IN (%s) ORDER BY name",
		sqlString(e.cfg.TenantID), strings.Join(names, ",")))
	if err != nil {
		return err
	}
	if len(kbs) != len(e.cfg.DatasetNames) {
		return fmt.Errorf("export: %d datasets named, %d found", len(e.cfg.DatasetNames), len(kbs))
	}
	e.tables["knowledgebase"] = kbs
	visual := map[string]bool{}
	for _, n := range e.cfg.VisualGraphDatasets {
		visual[n] = true
	}
	sel := Selection{TenantID: e.cfg.TenantID}
	for _, kb := range kbs {
		docs, err := e.mysql.Select(ctx, fmt.Sprintf("SELECT * FROM document WHERE kb_id = %s AND run = '3' ORDER BY id", sqlString(kb.Val("id"))))
		if err != nil {
			return err
		}
		if len(docs) == 0 {
			return fmt.Errorf("export: dataset %s has no parsed (run = '3') documents", kb.Val("name"))
		}
		d := Dataset{ID: kb.Val("id"), Name: kb.Val("name"), VisualGraph: visual[kb.Val("name")]}
		for _, doc := range docs {
			d.DocIDs = append(d.DocIDs, doc.Val("id"))
		}
		e.tables["document"] = append(e.tables["document"], docs...)
		sel.Datasets = append(sel.Datasets, d)
		e.cfg.log("dataset %s (%s): %d parsed documents, visual graph %v", d.Name, d.ID, len(d.DocIDs), d.VisualGraph)
	}
	e.manifest.Selection = sel
	return nil
}

func (e *Exporter) snapshot(ctx context.Context) (*Snapshot, error) {
	s := &Snapshot{At: time.Now().UTC(), Documents: map[string]DocState{}, Datasets: map[string]string{}, Counts: map[string]int64{}}
	sel := e.manifest.Selection
	kbIDs := make([]string, len(sel.Datasets))
	for i, d := range sel.Datasets {
		kbIDs[i] = d.ID
	}
	kbList, err := sqlIDList(kbIDs)
	if err != nil {
		return nil, err
	}
	docList, err := sqlIDList(sel.AllDocIDs())
	if err != nil {
		return nil, err
	}
	docs, err := e.mysql.Select(ctx, "SELECT id, run, progress, chunk_num, update_time FROM document WHERE id IN "+docList)
	if err != nil {
		return nil, err
	}
	for _, d := range docs {
		s.Documents[d.Val("id")] = DocState{Run: d.Val("run"), Progress: d.Val("progress"), ChunkNum: d.Val("chunk_num"), UpdateTime: d.Val("update_time")}
	}
	kbs, err := e.mysql.Select(ctx, "SELECT id, update_time FROM knowledgebase WHERE id IN "+kbList)
	if err != nil {
		return nil, err
	}
	for _, kb := range kbs {
		s.Datasets[kb.Val("id")] = kb.Val("update_time")
	}
	recent := time.Now().Add(-time.Hour).UnixMilli()
	active, err := e.mysql.Select(ctx, fmt.Sprintf("SELECT COUNT(*) AS n FROM task t JOIN document d ON d.id = t.doc_id WHERE d.kb_id IN %s AND t.progress >= 0 AND t.progress < 1 AND t.update_time > %d", kbList, recent))
	if err != nil {
		return nil, err
	}
	if len(active) == 1 {
		fmt.Sscan(active[0].Val("n"), &s.ActiveTasks)
	}
	for _, store := range sel.Stores() {
		count, err := e.qdrant.Count(ctx, store.Collection, store.Filter)
		if err != nil {
			return nil, fmt.Errorf("count %s/%s: %w", store.Name, store.DatasetID, err)
		}
		s.Counts[store.Name+"/"+store.DatasetID] = count
		time.Sleep(e.cfg.Pause)
	}
	return s, nil
}

func compareSnapshots(before, after *Snapshot) error {
	var diffs []string
	for id, b := range before.Documents {
		if a, ok := after.Documents[id]; !ok || a != b {
			diffs = append(diffs, fmt.Sprintf("document %s: %+v -> %+v", id, b, after.Documents[id]))
		}
	}
	for id, b := range before.Datasets {
		if a := after.Datasets[id]; a != b {
			diffs = append(diffs, fmt.Sprintf("dataset %s update_time %s -> %s", id, b, a))
		}
	}
	for key, b := range before.Counts {
		if a := after.Counts[key]; a != b {
			diffs = append(diffs, fmt.Sprintf("count %s %d -> %d", key, b, a))
		}
	}
	if len(diffs) > 0 {
		sort.Strings(diffs)
		return errors.New(strings.Join(diffs, "; "))
	}
	return nil
}

// checkCachedRows compares the knowledgebase and document rows selectScope
// read (and the export ships) with the before snapshot, which is read after
// them: a row that changed in between would ship stale beside store contents
// the snapshots vouch for.
func checkCachedRows(tables map[string][]Row, before *Snapshot) error {
	var diffs []string
	seen := map[string]bool{}
	for _, row := range tables["document"] {
		id := row.Val("id")
		state := DocState{Run: row.Val("run"), Progress: row.Val("progress"), ChunkNum: row.Val("chunk_num"), UpdateTime: row.Val("update_time")}
		if b, ok := before.Documents[id]; seen[id] || !ok || b != state {
			diffs = append(diffs, fmt.Sprintf("document %s: row %+v, snapshot %+v", id, state, before.Documents[id]))
		}
		seen[id] = true
	}
	for id := range before.Documents {
		if !seen[id] {
			diffs = append(diffs, fmt.Sprintf("document %s: in the snapshot, no row", id))
		}
	}
	seen = map[string]bool{}
	for _, row := range tables["knowledgebase"] {
		id := row.Val("id")
		if b, ok := before.Datasets[id]; seen[id] || !ok || b != row.Val("update_time") {
			diffs = append(diffs, fmt.Sprintf("dataset %s: row update_time %s, snapshot %s", id, row.Val("update_time"), before.Datasets[id]))
		}
		seen[id] = true
	}
	for id := range before.Datasets {
		if !seen[id] {
			diffs = append(diffs, fmt.Sprintf("dataset %s: in the snapshot, no row", id))
		}
	}
	if len(diffs) > 0 {
		sort.Strings(diffs)
		return errors.New(strings.Join(diffs, "; "))
	}
	return nil
}

// exportTables reads every SQL table of the scope.
func (e *Exporter) exportTables(ctx context.Context) error {
	sel := e.manifest.Selection
	docList, err := sqlIDList(sel.AllDocIDs())
	if err != nil {
		return err
	}
	docs := map[string]Row{}
	for _, row := range e.tables["document"] {
		docs[row.Val("id")] = row
	}
	f2d, err := e.mysql.Select(ctx, "SELECT * FROM file2document WHERE document_id IN "+docList+" ORDER BY id")
	if err != nil {
		return err
	}
	if len(f2d) != len(docs) {
		return fmt.Errorf("export: %d documents but %d file2document rows", len(docs), len(f2d))
	}
	e.tables["file2document"] = f2d
	fileIDs := make([]string, 0, len(f2d))
	fileDoc := map[string]string{}
	for _, row := range f2d {
		fileIDs = append(fileIDs, row.Val("file_id"))
		fileDoc[row.Val("file_id")] = row.Val("document_id")
	}
	fileList, err := sqlIDList(fileIDs)
	if err != nil {
		return err
	}
	files, err := e.mysql.Select(ctx, "SELECT * FROM file WHERE id IN "+fileList+" ORDER BY id")
	if err != nil {
		return err
	}
	if len(files) != len(fileIDs) {
		return fmt.Errorf("export: %d file ids but %d file rows", len(fileIDs), len(files))
	}
	parents := map[string]bool{}
	for _, f := range files {
		doc := docs[fileDoc[f.Val("id")]]
		if f.Val("source_type") != "knowledgebase" {
			return fmt.Errorf("export: file %s has source_type %q, the fork's knowledgebase address rule does not apply", f.Val("id"), f.Val("source_type"))
		}
		if f.Val("location") != doc.Val("location") {
			return fmt.Errorf("export: file %s location %q differs from document %s location %q", f.Val("id"), f.Val("location"), doc.Val("id"), doc.Val("location"))
		}
		parents[f.Val("parent_id")] = true
	}
	// The folder chain up to the self-parented root.
	var folders []Row
	seen := map[string]bool{}
	for len(parents) > 0 {
		ids := sortedKeys(parents)
		list, err := sqlIDList(ids)
		if err != nil {
			return err
		}
		rows, err := e.mysql.Select(ctx, "SELECT * FROM file WHERE id IN "+list+" ORDER BY id")
		if err != nil {
			return err
		}
		if len(rows) != len(ids) {
			return fmt.Errorf("export: folder ids %v: %d rows", ids, len(rows))
		}
		parents = map[string]bool{}
		for _, row := range rows {
			if row.Val("type") != "folder" || row.Val("tenant_id") != e.cfg.TenantID {
				return fmt.Errorf("export: parent %s is not a folder of the tenant", row.Val("id"))
			}
			seen[row.Val("id")] = true
			folders = append(folders, row)
			if parent := row.Val("parent_id"); parent != row.Val("id") && !seen[parent] {
				parents[parent] = true
			}
		}
	}
	e.tables["file"] = append(folders, files...)
	e.cfg.log("files: %d, folders: %d", len(files), len(folders))

	one := func(table, stmt string) (Row, error) {
		rows, err := e.mysql.Select(ctx, stmt)
		if err != nil {
			return nil, err
		}
		if len(rows) != 1 {
			return nil, fmt.Errorf("export: %s: %d rows, expected 1", table, len(rows))
		}
		e.tables[table] = rows
		return rows[0], nil
	}
	tenant := sqlString(e.cfg.TenantID)
	if _, err := one("tenant", "SELECT * FROM tenant WHERE id = "+tenant); err != nil {
		return err
	}
	if _, err := one("user", "SELECT id, nickname, create_time, create_date, update_time, update_date FROM user WHERE id = "+tenant); err != nil {
		return err
	}
	if _, err := one("user_tenant", "SELECT * FROM user_tenant WHERE user_id = "+tenant+" AND tenant_id = "+tenant+" AND role = 'owner'"); err != nil {
		return err
	}
	provider, err := one("tenant_model_provider", "SELECT * FROM tenant_model_provider WHERE tenant_id = "+tenant+" AND provider_name = 'HuggingFace'")
	if err != nil {
		return err
	}
	instance, err := one("tenant_model_instance", "SELECT id, instance_name, provider_id, status, extra, create_time, create_date, update_time, update_date FROM tenant_model_instance WHERE provider_id = "+sqlString(provider.Val("id"))+" AND instance_name = 'default'")
	if err != nil {
		return err
	}
	// The tenant_model rows the refs use: each dataset's tenant_embd_id and
	// the model named by its vision_retrieval_id, all on the default instance.
	modelIDs := map[string]bool{}
	modelNames := map[string]bool{}
	for _, kb := range e.tables["knowledgebase"] {
		if id := kb.Val("tenant_embd_id"); id != "" {
			modelIDs[id] = true
		}
		flat, err := flatParserConfig(kb, "knowledgebase")
		if err != nil {
			return err
		}
		if ref, _ := flat["vision_retrieval_id"].(string); ref != "" {
			name, rest, _ := strings.Cut(ref, "@")
			if inst, factory, _ := strings.Cut(rest, "@"); inst != "default" || factory != "HuggingFace" {
				return fmt.Errorf("export: dataset %s vision_retrieval_id %q is not on default@HuggingFace", kb.Val("id"), ref)
			}
			modelNames[name] = true
		}
	}
	idList, err := sqlIDList(sortedKeys(modelIDs))
	if err != nil {
		return fmt.Errorf("export: the datasets' tenant_embd_id: %w", err)
	}
	if len(modelNames) == 0 {
		return errors.New("export: no dataset names a vision_retrieval_id")
	}
	names := make([]string, 0, len(modelNames))
	for _, n := range sortedKeys(modelNames) {
		names = append(names, sqlString(n))
	}
	models, err := e.mysql.Select(ctx, fmt.Sprintf("SELECT * FROM tenant_model WHERE instance_id = %s AND (id IN %s OR model_name IN (%s)) ORDER BY id",
		sqlString(instance.Val("id")), idList, strings.Join(names, ",")))
	if err != nil {
		return err
	}
	for id := range modelIDs {
		found := false
		for _, m := range models {
			found = found || m.Val("id") == id
		}
		if !found {
			return fmt.Errorf("export: tenant_embd_id %s is not a model of the default instance", id)
		}
	}
	e.tables["tenant_model"] = models
	if _, err := one("system_settings", "SELECT * FROM system_settings WHERE name = "+sqlString("qdrant.text_lexical_migration."+textCollection(e.cfg.TenantID))); err != nil {
		return err
	}
	for table, rows := range e.tables {
		if err := writeJSON(filepath.Join(e.cfg.Dir, "sql", table+".json"), rows); err != nil {
			return err
		}
		e.manifest.Tables[table] = len(rows)
	}
	return nil
}

// exportStores scrolls every selected store into batch files.
func (e *Exporter) exportStores(ctx context.Context) error {
	sel := e.manifest.Selection
	infos := map[string]map[string]any{}
	for _, store := range sel.Stores() {
		if _, done := infos[store.Collection]; done {
			continue
		}
		info, exists, err := e.qdrant.CollectionInfo(ctx, store.Collection)
		if err != nil {
			return err
		}
		if !exists {
			return fmt.Errorf("export: collection %s is absent in production", store.Collection)
		}
		infos[store.Collection] = info
		file := filepath.Join("qdrant", store.Collection+".info.json")
		if err := writeJSON(filepath.Join(e.cfg.Dir, file), info); err != nil {
			return err
		}
		e.manifest.Collections[store.Collection] = file
	}
	for _, d := range sel.Datasets {
		flat, err := flatParserConfig(e.rowByID("knowledgebase", d.ID), "knowledgebase")
		if err != nil {
			return err
		}
		settings, err := visionSettingsFor(flat, infos[visionCollection(sel.TenantID, d.ID)])
		if err != nil {
			return fmt.Errorf("export: dataset %s vision settings: %w", d.Name, err)
		}
		e.manifest.VisionSettings[d.ID] = settings
	}
	for _, store := range sel.Stores() {
		result, err := e.exportStore(ctx, store)
		if err != nil {
			return err
		}
		e.manifest.Stores = append(e.manifest.Stores, *result)
	}
	return nil
}

func (e *Exporter) rowByID(table, id string) Row {
	for _, row := range e.tables[table] {
		if row.Val("id") == id {
			return row
		}
	}
	return nil
}

func (e *Exporter) exportStore(ctx context.Context, store Store) (*StoreResult, error) {
	start := time.Now()
	dir := filepath.Join("qdrant", store.Name+"-"+store.DatasetID)
	if err := os.MkdirAll(filepath.Join(e.cfg.Dir, dir), 0o755); err != nil {
		return nil, err
	}
	result := &StoreResult{Store: store}
	digest := NewDigester()
	collectionDigest := e.digests[store.Collection]
	if collectionDigest == nil {
		collectionDigest = NewDigester()
		e.digests[store.Collection] = collectionDigest
	}
	kinds := map[string]bool{}
	var offset any
	var total int64
	for page := 1; ; page++ {
		scrolled, err := e.qdrant.Scroll(ctx, store.Collection, store.Filter, store.PageSize, offset, true)
		if err != nil {
			return nil, fmt.Errorf("export %s/%s page %d: %w", store.Name, store.DatasetID, page, err)
		}
		if len(scrolled.Points) == 0 && scrolled.Next != nil {
			return nil, fmt.Errorf("export %s/%s page %d: empty page with a next offset", store.Name, store.DatasetID, page)
		}
		if len(scrolled.Points) > 0 {
			file := filepath.Join(dir, fmt.Sprintf("batch-%05d.bin", page))
			if err := WriteBatch(filepath.Join(e.cfg.Dir, file), scrolled.Points); err != nil {
				return nil, err
			}
			result.Files = append(result.Files, file)
			for _, p := range scrolled.Points {
				if err := digest.Add(p); err != nil {
					return nil, err
				}
				if err := collectionDigest.Add(p); err != nil {
					return nil, fmt.Errorf("export %s/%s: %w (selected by two stores)", store.Name, store.DatasetID, err)
				}
				if store.Name == "text" || store.Name == "vision" {
					images, err := ImageRefs(p, store.DatasetID)
					if err != nil {
						return nil, err
					}
					for _, ref := range images {
						e.addRef(ref)
					}
				}
				kinds[p.vectorKinds()] = true
				payload, err := p.payloadMap()
				if err != nil {
					return nil, err
				}
				if docID, _ := payload["doc_id"].(string); docID != "" {
					result.WithDoc++
					if store.Name == "text" {
						e.manifest.ChunkCounts[docID]++
					}
				}
			}
			total += int64(len(scrolled.Points))
			result.Pages = page
		}
		if scrolled.Next == nil {
			break
		}
		offset = scrolled.Next
		time.Sleep(e.cfg.Pause)
	}
	count, err := e.qdrant.Count(ctx, store.Collection, store.Filter)
	if err != nil {
		return nil, err
	}
	if count != total {
		return nil, fmt.Errorf("export %s/%s: scrolled %d points, production counts %d", store.Name, store.DatasetID, total, count)
	}
	result.Count, result.Digest, result.Vectors = total, digest.Sum(), strings.Join(sortedKeys(kinds), "; ")
	result.Duration = time.Since(start).String()
	e.manifest.Digests[store.Collection] = collectionDigest.Sum()
	e.cfg.log("store %s/%s: %d points, %d pages, digest %s (%s)", store.Name, store.DatasetID, total, result.Pages, result.Digest, result.Duration)
	return result, nil
}

// addRef records one referenced object; an image reference wins over a
// source or thumbnail at the same address (it is inventoried).
func (e *Exporter) addRef(ref ObjectRef) {
	key := [2]string{ref.Bucket, ref.Key}
	if existing, ok := e.refs[key]; ok && existing.Kind == "image" {
		return
	}
	e.refs[key] = ref
}

// exportObjects adds the documents' sources and thumbnails to the image
// references collected while scrolling, asserts every object is present, then
// copies each one.
func (e *Exporter) exportObjects(ctx context.Context) error {
	for _, row := range e.tables["document"] {
		e.addRef(SourceRef(row.Val("kb_id"), row.Val("id"), row.Val("location")))
		if ref, ok := ThumbnailRef(row.Val("kb_id"), row.Val("id"), row.Val("thumbnail")); ok {
			e.addRef(ref)
		}
	}
	refs := e.refs
	keys := make([][2]string, 0, len(refs))
	for key := range refs {
		keys = append(keys, key)
	}
	sort.Slice(keys, func(i, j int) bool {
		return keys[i][0] < keys[j][0] || (keys[i][0] == keys[j][0] && keys[i][1] < keys[j][1])
	})
	var missing []string
	sizes := map[[2]string]int64{}
	for _, key := range keys {
		size, exists, err := e.objects.Stat(ctx, key[0], key[1])
		if err != nil {
			return err
		}
		if !exists {
			missing = append(missing, key[0]+"/"+key[1])
		}
		sizes[key] = size
	}
	if len(missing) > 0 {
		return fmt.Errorf("export: %d referenced objects are missing in production: %s", len(missing), strings.Join(missing, ", "))
	}
	e.cfg.log("objects: %d referenced, all present", len(keys))
	for i, key := range keys {
		data, err := e.objects.Get(ctx, key[0], key[1])
		if err != nil {
			return err
		}
		if int64(len(data)) != sizes[key] {
			return fmt.Errorf("export: object %s/%s read %d bytes, stat said %d", key[0], key[1], len(data), sizes[key])
		}
		sum := sha256.Sum256(data)
		file := filepath.Join("objects", objectFileName(key[0], key[1]))
		if err := os.WriteFile(filepath.Join(e.cfg.Dir, file), data, 0o644); err != nil {
			return err
		}
		e.manifest.Objects = append(e.manifest.Objects, ObjectRecord{ObjectRef: refs[key], Size: int64(len(data)), SHA256: hex.EncodeToString(sum[:]), File: file})
		if i%1000 == 999 {
			e.cfg.log("objects: %d/%d copied", i+1, len(keys))
		}
		time.Sleep(e.cfg.Pause / 25)
	}
	return nil
}

// objectFileName is the export file of a logical object: keys may hold path
// separators and arbitrary characters, so the file is named by hash.
func objectFileName(bucket, key string) string {
	sum := sha256.Sum256([]byte(bucket + "/" + key))
	return hex.EncodeToString(sum[:])
}

// finish checks the ledgers, hashes every file and writes the manifest.
func (e *Exporter) finish() (string, error) {
	for client, l := range e.ledgers {
		if err := l.Close(); err != nil {
			return "", err
		}
		n, err := CheckLedgerFile(filepath.Join(e.cfg.Dir, "ledger", client+".jsonl"))
		if err != nil {
			return "", fmt.Errorf("export: production request ledger: %w", err)
		}
		e.manifest.Ledgers[client] = n
	}
	err := filepath.WalkDir(e.cfg.Dir, func(path string, d os.DirEntry, err error) error {
		if err != nil || d.IsDir() {
			return err
		}
		rel, _ := filepath.Rel(e.cfg.Dir, path)
		if rel == "manifest.json" {
			return nil
		}
		sum, err := fileSHA256(path)
		if err != nil {
			return err
		}
		e.manifest.Files[filepath.ToSlash(rel)] = sum
		return nil
	})
	if err != nil {
		return "", err
	}
	data, err := json.MarshalIndent(e.manifest, "", " ")
	if err != nil {
		return "", err
	}
	path := filepath.Join(e.cfg.Dir, "manifest.json")
	if err := os.WriteFile(path, data, 0o644); err != nil {
		return "", err
	}
	sum := sha256.Sum256(data)
	return hex.EncodeToString(sum[:]), nil
}

func fileSHA256(path string) (string, error) {
	f, err := os.Open(path)
	if err != nil {
		return "", err
	}
	defer f.Close()
	h := sha256.New()
	if _, err := io.Copy(h, f); err != nil {
		return "", err
	}
	return hex.EncodeToString(h.Sum(nil)), nil
}

func writeJSON(path string, value any) error {
	data, err := json.MarshalIndent(value, "", " ")
	if err != nil {
		return err
	}
	return os.WriteFile(path, data, 0o644)
}

func readJSON(path string, value any) error {
	data, err := os.ReadFile(path)
	if err != nil {
		return err
	}
	d := json.NewDecoder(strings.NewReader(string(data)))
	d.UseNumber()
	return d.Decode(value)
}
