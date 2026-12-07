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
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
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
	// Pause is the wait between scroll pages; each object worker waits
	// Pause/25 after each of its object requests.
	Pause time.Duration
	// ObjectWorkers is how many object requests run at once (default
	// defaultObjectWorkers, at most maxObjectWorkers).
	ObjectWorkers int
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

// DatasetState is one knowledgebase row's consistency state: the sha256 of
// each column's text ("NULL" for SQL NULL), every column except
// datasetVolatileColumns.
type DatasetState map[string]string

// datasetVolatileColumns are the knowledgebase columns a parse of any
// document of the dataset changes. The import recomputes doc_num, chunk_num
// and token_num from the copied documents. update_time/update_date are
// volatile informational stamps that move with them: the lab row keeps the
// shipped (selection-time) value. Every other column is compared, including
// parser_config (the vision settings, parent_child and the fork profile come
// from it) and the *_task_id columns (queuing a dataset-level task, such as a
// visual-graph build, writes its id there; the task rows themselves are
// compared through Snapshot.Tasks).
var datasetVolatileColumns = map[string]bool{"doc_num": true, "chunk_num": true, "token_num": true, "update_time": true, "update_date": true}

// datasetState digests a knowledgebase row (selectDatasetsByName and
// selectDatasetStates both read SELECT *, so both yield the same columns).
func datasetState(row Row) DatasetState {
	state := DatasetState{}
	for column, value := range row {
		if datasetVolatileColumns[column] {
			continue
		}
		if value == nil {
			state[column] = "NULL"
			continue
		}
		sum := sha256.Sum256([]byte(*value))
		state[column] = hex.EncodeToString(sum[:])
	}
	return state
}

// diffDatasetState names the columns whose digests differ, in order.
func diffDatasetState(a, b DatasetState) []string {
	var columns []string
	for column, v := range a {
		if w, ok := b[column]; !ok || w != v {
			columns = append(columns, column)
		}
	}
	for column := range b {
		if _, ok := a[column]; !ok {
			columns = append(columns, column)
		}
	}
	sort.Strings(columns)
	return columns
}

// TaskState is one dataset-level task row's state as the server prints it;
// Absent marks an id a knowledgebase row names without a task row.
type TaskState struct {
	Progress   string `json:"progress,omitempty"`
	UpdateTime string `json:"update_time,omitempty"`
	Absent     bool   `json:"absent,omitempty"`
}

// Snapshot is the consistency snapshot taken before and after the export.
// Tasks holds every task a selected knowledgebase row names in a *_task_id
// column, by id. Sources holds, per visual-graph store (name/dataset), the
// digest of every selected point's (id, source_id): a purge of a document
// that is not selected rewrites source_id on shared rows in place, leaving
// ids, filter membership and counts unchanged.
type Snapshot struct {
	At          time.Time               `json:"at"`
	Documents   map[string]DocState     `json:"documents"`
	Datasets    map[string]DatasetState `json:"datasets"`
	Counts      map[string]int64        `json:"counts"`
	ActiveTasks int64                   `json:"active_tasks"`
	Tasks       map[string]TaskState    `json:"dataset_tasks"`
	Sources     map[string]string       `json:"visual_graph_sources"`
}

// StoreResult is one exported store. Sources is, for a visual-graph store,
// the (id, source_id) digest of the copied points (Snapshot.Sources).
type StoreResult struct {
	Store    Store    `json:"store"`
	Count    int64    `json:"count"`
	Files    []string `json:"files"`
	Digest   string   `json:"digest"`
	Sources  string   `json:"sources,omitempty"`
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
const ManifestFormat = "labdata-export-3"

// Exporter runs the production read.
type Exporter struct {
	cfg      ExportConfig
	ledgers  map[string]*Ledger
	mysql    *ProdMySQL
	qdrant   *Qdrant
	objects  objectSource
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

// objectSource is production's object store as the export reads it
// (*ObjectStore).
type objectSource interface {
	Stat(ctx context.Context, bucket, key string) (int64, bool, error)
	CopyTo(ctx context.Context, bucket, key string, w io.Writer) (int64, error)
}

// Object worker bounds. Each worker waits Pause/25 after each request, so
// production's MinIO sees at most ObjectWorkers / (request time + Pause/25)
// requests per second: about 4 / (8 ms + 10 ms) ≈ 220/s at the defaults.
const (
	defaultObjectWorkers = 4
	maxObjectWorkers     = 8
)

// Export runs the whole export and returns the manifest's sha256.
func Export(ctx context.Context, cfg ExportConfig) (string, error) {
	if cfg.Pause == 0 {
		cfg.Pause = 250 * time.Millisecond
	}
	if cfg.ObjectWorkers == 0 {
		cfg.ObjectWorkers = defaultObjectWorkers
	}
	if cfg.ObjectWorkers < 1 || cfg.ObjectWorkers > maxObjectWorkers {
		return "", fmt.Errorf("export: %d object workers, admitted 1 to %d", cfg.ObjectWorkers, maxObjectWorkers)
	}
	if cfg.Dir == "" || cfg.TenantID == "" || len(cfg.DatasetNames) == 0 {
		return "", errors.New("export: dir, tenant and dataset names are required")
	}
	if entries, err := os.ReadDir(cfg.Dir); err == nil && len(entries) > 0 {
		return "", fmt.Errorf("export: %s is not empty", cfg.Dir)
	}
	e := newExporter(cfg)
	defer e.closeLedgers()
	if err := e.openLedgers(); err != nil {
		return "", err
	}
	var err error
	if e.mysql, err = OpenProdMySQL(ctx, cfg.MySQLAddr, cfg.MySQLUser, cfg.MySQLPasswordFile, cfg.MySQLDatabase, e.ledgers["mysql"]); err != nil {
		return "", err
	}
	defer e.mysql.Close()
	e.qdrant = NewProdQdrant(cfg.QdrantURL, e.ledgers["qdrant"])
	store, err := NewProdObjectStore(cfg.Objects, e.ledgers["minio"])
	if err != nil {
		return "", err
	}
	e.objects = store
	if err := e.run(ctx); err != nil {
		return "", err
	}
	return e.finish()
}

// openLedgers creates the export layout and the three request ledgers.
func (e *Exporter) openLedgers() error {
	for _, sub := range []string{"ledger", "sql", "qdrant", "objects"} {
		if err := os.MkdirAll(filepath.Join(e.cfg.Dir, sub), 0o755); err != nil {
			return err
		}
	}
	for _, client := range []string{"mysql", "qdrant", "minio"} {
		l, err := OpenLedger(filepath.Join(e.cfg.Dir, "ledger", client+".jsonl"))
		if err != nil {
			return err
		}
		e.ledgers[client] = l
	}
	return nil
}

// closeLedgers syncs and closes every ledger on any exit; after finish closed
// them it does nothing.
func (e *Exporter) closeLedgers() {
	for _, l := range e.ledgers {
		_ = l.Close()
	}
}

// syncLedgers makes every recorded request durable; run calls it at each
// phase end.
func (e *Exporter) syncLedgers() error {
	for client, l := range e.ledgers {
		if err := l.Sync(); err != nil {
			return fmt.Errorf("export: %s ledger: %w", client, err)
		}
	}
	return nil
}

func newExporter(cfg ExportConfig) *Exporter {
	return &Exporter{cfg: cfg, ledgers: map[string]*Ledger{}, tables: map[string][]Row{},
		digests: map[string]*Digester{}, refs: map[[2]string]ObjectRef{},
		manifest: Manifest{Format: ManifestFormat, CreatedAt: time.Now().UTC(), QdrantImage: cfg.QdrantImage, Tables: map[string]int{},
			Collections: map[string]string{}, Digests: map[string]string{}, VisionSettings: map[string]map[string]string{},
			ChunkCounts: map[string]int64{}, Ledgers: map[string]int{}, ColumnMaps: ColumnMaps, Files: map[string]string{}}}
}

// run reads production phase by phase; the request ledgers are synced at the
// end of each phase (and on every exit by Export's closeLedgers).
func (e *Exporter) run(ctx context.Context) error {
	if err := e.selectScope(ctx); err != nil {
		return err
	}
	before, err := e.snapshot(ctx)
	if err != nil {
		return fmt.Errorf("export: snapshot before: %w", err)
	}
	e.manifest.Before = *before
	if err := checkCachedRows(e.tables, before); err != nil {
		return fmt.Errorf("export: production changed between the selection and the snapshot: %w", err)
	}
	if err := e.syncLedgers(); err != nil {
		return err
	}
	if err := e.exportTables(ctx); err != nil {
		return err
	}
	if err := e.syncLedgers(); err != nil {
		return err
	}
	if err := e.exportStores(ctx); err != nil {
		return err
	}
	if err := checkCopiedSources(before, e.manifest.Stores); err != nil {
		return fmt.Errorf("export: visual-graph source_id changed between the snapshot and the copy: %w", err)
	}
	if err := e.syncLedgers(); err != nil {
		return err
	}
	if err := e.exportObjects(ctx); err != nil {
		return err
	}
	if err := e.syncLedgers(); err != nil {
		return err
	}
	after, err := e.snapshot(ctx)
	if err != nil {
		return fmt.Errorf("export: snapshot after: %w", err)
	}
	e.manifest.After = *after
	if err := compareSnapshots(before, after); err != nil {
		return fmt.Errorf("export: production changed during the export: %w", err)
	}
	return e.syncLedgers()
}

// selectScope reads the datasets and their parsed documents.
func (e *Exporter) selectScope(ctx context.Context) error {
	kbs, err := e.mysql.Select(ctx, selectDatasetsByName, e.cfg.TenantID, e.cfg.DatasetNames)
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
		docs, err := e.mysql.Select(ctx, selectParsedDocuments, kb.Val("id"))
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

// inFlightWindow is how recently a task row with 0 <= progress < 1 must have
// been updated to count as running. An older row is abandoned, such as a
// visual-graph task left at 0.392398 since 2026-08-01.
const inFlightWindow = time.Hour

// snapshot reads the consistency state and refuses while a task of a selected
// document, or a dataset-level task a selected knowledgebase row names, is in
// flight; the export takes it before and after the copy, so both refuse, and
// compareSnapshots refuses any difference between the two. Tasks of the
// datasets' other documents (production parsing them meanwhile) are not
// counted: their parses change only the columns datasetVolatileColumns
// leaves out. A dataset-level build (a visual-graph build runs under doc_id
// graph_raptor_x) is seen through its task row: its progress and update_time
// move while it rewrites the stores, even when visual_graph_task_id and the
// counts end where they began. Queuing a new one writes its *_task_id. A purge
// of a non-selected document that rewrites source_id on copied visual-graph
// rows is seen through the (id, source_id) digest.
func (e *Exporter) snapshot(ctx context.Context) (*Snapshot, error) {
	s := &Snapshot{At: time.Now().UTC(), Documents: map[string]DocState{}, Datasets: map[string]DatasetState{}, Counts: map[string]int64{},
		Tasks: map[string]TaskState{}, Sources: map[string]string{}}
	sel := e.manifest.Selection
	kbIDs := make([]string, len(sel.Datasets))
	for i, d := range sel.Datasets {
		kbIDs[i] = d.ID
	}
	docs, err := e.mysql.Select(ctx, selectDocumentStates, sel.AllDocIDs())
	if err != nil {
		return nil, err
	}
	for _, d := range docs {
		s.Documents[d.Val("id")] = DocState{Run: d.Val("run"), Progress: d.Val("progress"), ChunkNum: d.Val("chunk_num"), UpdateTime: d.Val("update_time")}
	}
	kbs, err := e.mysql.Select(ctx, selectDatasetStates, kbIDs)
	if err != nil {
		return nil, err
	}
	for _, kb := range kbs {
		s.Datasets[kb.Val("id")] = datasetState(kb)
	}
	recent := time.Now().Add(-inFlightWindow).UnixMilli()
	active, err := e.mysql.Select(ctx, selectActiveTasks, sel.AllDocIDs(), recent)
	if err != nil {
		return nil, err
	}
	if s.ActiveTasks, err = activeTaskCount(active); err != nil {
		return nil, err
	}
	if s.ActiveTasks > 0 {
		return nil, fmt.Errorf("%d task rows of the selected documents are in flight (0 <= progress < 1, updated in the last hour)", s.ActiveTasks)
	}
	if err := e.snapshotTasks(ctx, s, kbs, recent); err != nil {
		return nil, err
	}
	// The vision collections are named from this snapshot's own rows, so a
	// generation bump between before and after changes vision_generation in
	// Datasets and compareSnapshots refuses.
	generations, err := visionGenerations(kbs)
	if err != nil {
		return nil, err
	}
	stores, err := sel.Stores(generations)
	if err != nil {
		return nil, err
	}
	for _, store := range stores {
		count, err := e.qdrant.Count(ctx, store.Collection, store.Filter)
		if err != nil {
			return nil, fmt.Errorf("count %s/%s: %w", store.Name, store.DatasetID, err)
		}
		s.Counts[store.Name+"/"+store.DatasetID] = count
		time.Sleep(e.cfg.Pause)
		if store.Name == "visual_graph" {
			if s.Sources[store.Name+"/"+store.DatasetID], err = e.sourceDigest(ctx, store); err != nil {
				return nil, fmt.Errorf("source_id digest %s/%s: %w", store.Name, store.DatasetID, err)
			}
		}
	}
	return s, nil
}

// activeTaskCount reads the one row of selectActiveTasks; a missing, extra or
// unparsable row refuses instead of reading as 0.
func activeTaskCount(rows []Row) (int64, error) {
	if len(rows) != 1 {
		return 0, fmt.Errorf("active task count: %d rows", len(rows))
	}
	n, err := strconv.ParseInt(rows[0].Val("n"), 10, 64)
	if err != nil {
		return 0, fmt.Errorf("active task count %q: %w", rows[0].Val("n"), err)
	}
	return n, nil
}

// datasetTaskIDs lists every non-empty *_task_id value of the knowledgebase
// rows, sorted and unique.
func datasetTaskIDs(kbs []Row) []string {
	ids := map[string]bool{}
	for _, kb := range kbs {
		for column, value := range kb {
			if strings.HasSuffix(column, "_task_id") && value != nil && *value != "" {
				ids[*value] = true
			}
		}
	}
	return sortedKeys(ids)
}

// snapshotTasks records the task rows the knowledgebase rows name and refuses
// while one is in flight: 0 <= progress < 1 and updated after recent (ms). A
// running row whose update_time is NULL or unparsable, or whose progress is
// unparsable, refuses too. No named id sends no statement.
func (e *Exporter) snapshotTasks(ctx context.Context, s *Snapshot, kbs []Row, recent int64) error {
	ids := datasetTaskIDs(kbs)
	if len(ids) == 0 {
		return nil
	}
	rows, err := e.mysql.Select(ctx, selectTaskStates, ids)
	if err != nil {
		return err
	}
	for _, id := range ids {
		s.Tasks[id] = TaskState{Absent: true}
	}
	var running []string
	for _, row := range rows {
		id := row.Val("id")
		if state, ok := s.Tasks[id]; !ok || !state.Absent {
			return fmt.Errorf("task %s: unexpected or repeated row", id)
		}
		s.Tasks[id] = TaskState{Progress: row.Val("progress"), UpdateTime: row.Val("update_time")}
		progress, err := strconv.ParseFloat(row.Val("progress"), 64)
		if err != nil {
			return fmt.Errorf("task %s progress %q: %w", id, row.Val("progress"), err)
		}
		if progress < 0 || progress >= 1 {
			continue
		}
		updated, err := strconv.ParseInt(row.Val("update_time"), 10, 64)
		if err != nil {
			return fmt.Errorf("task %s at progress %s has update_time %q: %w", id, row.Val("progress"), row.Val("update_time"), err)
		}
		if updated > recent {
			running = append(running, id)
		}
	}
	if len(running) > 0 {
		return fmt.Errorf("dataset tasks %s are in flight (0 <= progress < 1, updated in the last hour)", strings.Join(running, ", "))
	}
	return nil
}

// sourcePoint reduces a visual-graph point to its id and source_id, the
// field a purge of another document rewrites in place
// (detach_document_qdrant_ownership); a point without source_id reads null.
func sourcePoint(p Point) (Point, error) {
	payload, err := p.payloadMap()
	if err != nil {
		return Point{}, err
	}
	return Point{ID: p.ID, Payload: canonicalJSON(map[string]any{"source_id": payload["source_id"]})}, nil
}

// sourceDigestPage is the page size of the source_id scroll: only one payload
// field and no vectors travel, so a page is small.
const sourceDigestPage = 1024

// sourceDigest scrolls a visual-graph store with only source_id and no
// vectors and digests every point's (id, source_id).
func (e *Exporter) sourceDigest(ctx context.Context, store Store) (string, error) {
	digest := NewDigester()
	var offset any
	for {
		page, err := e.qdrant.ScrollFields(ctx, store.Collection, store.Filter, sourceDigestPage, offset, []string{"source_id"})
		if err != nil {
			return "", err
		}
		if len(page.Points) == 0 && page.Next != nil {
			return "", errors.New("empty page with a next offset")
		}
		for _, p := range page.Points {
			reduced, err := sourcePoint(p)
			if err != nil {
				return "", err
			}
			if err := digest.Add(reduced); err != nil {
				return "", err
			}
		}
		if page.Next == nil {
			return digest.Sum(), nil
		}
		offset = page.Next
		time.Sleep(e.cfg.Pause)
	}
}

// checkCopiedSources compares each copied visual-graph store's (id,
// source_id) digest with the before snapshot's: with compareSnapshots
// (before against after) the copy equals one production state.
func checkCopiedSources(before *Snapshot, stores []StoreResult) error {
	var diffs []string
	seen := map[string]bool{}
	for _, r := range stores {
		if r.Store.Name != "visual_graph" {
			continue
		}
		key := r.Store.Name + "/" + r.Store.DatasetID
		seen[key] = true
		if b, ok := before.Sources[key]; !ok || b != r.Sources {
			diffs = append(diffs, fmt.Sprintf("store %s: copied source_id digest %s, before %s", key, r.Sources, before.Sources[key]))
		}
	}
	for key := range before.Sources {
		if !seen[key] {
			diffs = append(diffs, fmt.Sprintf("store %s: in the snapshot, not copied", key))
		}
	}
	if len(diffs) > 0 {
		sort.Strings(diffs)
		return errors.New(strings.Join(diffs, "; "))
	}
	return nil
}

func compareSnapshots(before, after *Snapshot) error {
	var diffs []string
	for id, b := range before.Documents {
		if a, ok := after.Documents[id]; !ok || a != b {
			diffs = append(diffs, fmt.Sprintf("document %s: %+v -> %+v", id, b, after.Documents[id]))
		}
	}
	for id, b := range before.Datasets {
		a, ok := after.Datasets[id]
		if !ok {
			diffs = append(diffs, fmt.Sprintf("dataset %s: no row after", id))
		} else if columns := diffDatasetState(b, a); len(columns) > 0 {
			diffs = append(diffs, fmt.Sprintf("dataset %s columns changed: %s", id, strings.Join(columns, ", ")))
		}
	}
	for key, b := range before.Counts {
		if a := after.Counts[key]; a != b {
			diffs = append(diffs, fmt.Sprintf("count %s %d -> %d", key, b, a))
		}
	}
	for id, b := range before.Tasks {
		if a, ok := after.Tasks[id]; !ok || a != b {
			diffs = append(diffs, fmt.Sprintf("dataset task %s: %+v -> %+v", id, b, after.Tasks[id]))
		}
	}
	for id, a := range after.Tasks {
		if _, ok := before.Tasks[id]; !ok {
			diffs = append(diffs, fmt.Sprintf("dataset task %s: only after, %+v", id, a))
		}
	}
	for key, b := range before.Sources {
		if a, ok := after.Sources[key]; !ok || a != b {
			diffs = append(diffs, fmt.Sprintf("visual-graph source_id digest %s: %s -> %s", key, b, after.Sources[key]))
		}
	}
	for key := range after.Sources {
		if _, ok := before.Sources[key]; !ok {
			diffs = append(diffs, fmt.Sprintf("visual-graph source_id digest %s: only after", key))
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
		b, ok := before.Datasets[id]
		switch {
		case seen[id]:
			diffs = append(diffs, fmt.Sprintf("dataset %s: two rows", id))
		case !ok:
			diffs = append(diffs, fmt.Sprintf("dataset %s: a row, not in the snapshot", id))
		default:
			if columns := diffDatasetState(datasetState(row), b); len(columns) > 0 {
				diffs = append(diffs, fmt.Sprintf("dataset %s: row and snapshot differ in %s", id, strings.Join(columns, ", ")))
			}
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
	docs := map[string]Row{}
	for _, row := range e.tables["document"] {
		docs[row.Val("id")] = row
	}
	// Two documents of one dataset naming one key would import as two owners
	// of one object (a legacy link onto another upload's key).
	named := map[string]string{}
	for _, id := range sortedKeys(docs) {
		row := docs[id]
		if row.Val("location") == "" {
			continue
		}
		key := row.Val("kb_id") + "\x00" + row.Val("location")
		if other, seen := named[key]; seen {
			return fmt.Errorf("export: documents %s and %s of dataset %s name the same key %q; each selected document needs an object of its own",
				other, id, row.Val("kb_id"), row.Val("location"))
		}
		named[key] = id
	}
	f2d, err := e.mysql.Select(ctx, selectFile2Documents, sel.AllDocIDs())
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
		if other, shared := fileDoc[row.Val("file_id")]; shared {
			return fmt.Errorf("export: documents %s and %s share file %s; each selected document needs a file of its own",
				other, row.Val("document_id"), row.Val("file_id"))
		}
		fileIDs = append(fileIDs, row.Val("file_id"))
		fileDoc[row.Val("file_id")] = row.Val("document_id")
	}
	files, err := e.mysql.Select(ctx, selectFiles, fileIDs)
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
		rows, err := e.mysql.Select(ctx, selectFiles, ids)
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

	one := func(table string, t *selectTemplate, args ...any) (Row, error) {
		rows, err := e.mysql.Select(ctx, t, args...)
		if err != nil {
			return nil, err
		}
		if len(rows) != 1 {
			return nil, fmt.Errorf("export: %s: %d rows, expected 1", table, len(rows))
		}
		e.tables[table] = rows
		return rows[0], nil
	}
	tenant := e.cfg.TenantID
	if _, err := one("tenant", selectTenant, tenant); err != nil {
		return err
	}
	if _, err := one("user", selectUser, tenant); err != nil {
		return err
	}
	if _, err := one("user_tenant", selectUserTenant, tenant, tenant); err != nil {
		return err
	}
	provider, err := one("tenant_model_provider", selectProvider, tenant)
	if err != nil {
		return err
	}
	instance, err := one("tenant_model_instance", selectInstance, provider.Val("id"))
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
	if len(modelIDs) == 0 {
		return errors.New("export: no dataset names a tenant_embd_id")
	}
	if len(modelNames) == 0 {
		return errors.New("export: no dataset names a vision_retrieval_id")
	}
	models, err := e.mysql.Select(ctx, selectTenantModels, instance.Val("id"), sortedKeys(modelIDs), sortedKeys(modelNames))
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
	if _, err := one("system_settings", selectLexicalMigration, tenant); err != nil {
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

// exportStores scrolls every selected store into batch files. The vision
// collections are named from the exported knowledgebase rows, which
// checkCachedRows held equal to the before snapshot.
func (e *Exporter) exportStores(ctx context.Context) error {
	sel := e.manifest.Selection
	infos := map[string]map[string]any{}
	generations, err := visionGenerations(e.tables["knowledgebase"])
	if err != nil {
		return err
	}
	stores, err := sel.Stores(generations)
	if err != nil {
		return err
	}
	for _, store := range stores {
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
		vision, err := visionCollection(sel.TenantID, d.ID, generations[d.ID])
		if err != nil {
			return err
		}
		settings, err := visionSettingsFor(flat, infos[vision])
		if err != nil {
			return fmt.Errorf("export: dataset %s vision settings: %w", d.Name, err)
		}
		e.manifest.VisionSettings[d.ID] = settings
	}
	for _, store := range stores {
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
	var sources *Digester
	if store.Name == "visual_graph" {
		sources = NewDigester()
	}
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
				if sources != nil {
					reduced, err := sourcePoint(p)
					if err != nil {
						return nil, err
					}
					if err := sources.Add(reduced); err != nil {
						return nil, err
					}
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
	if sources != nil {
		result.Sources = sources.Sum()
	}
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
// references collected while scrolling, asserts every object is present
// (HEAD each), then copies each one (GET). Both passes run ObjectWorkers
// requests at once; each request is ledgered on its own, results land in the
// sorted key order, so the manifest does not depend on completion order.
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
	workers := e.cfg.ObjectWorkers
	if workers < 1 {
		workers = 1
	}
	pause := e.cfg.Pause / 25
	sizes := make([]int64, len(keys))
	present := make([]bool, len(keys))
	err := forEachIndex(ctx, workers, len(keys), func(ctx context.Context, i int) error {
		var err error
		sizes[i], present[i], err = e.objects.Stat(ctx, keys[i][0], keys[i][1])
		time.Sleep(pause)
		return err
	})
	if err != nil {
		return err
	}
	var missing []string
	for i, key := range keys {
		if !present[i] {
			missing = append(missing, key[0]+"/"+key[1])
		}
	}
	if len(missing) > 0 {
		return fmt.Errorf("export: %d referenced objects are missing in production: %s", len(missing), strings.Join(missing, ", "))
	}
	e.cfg.log("objects: %d referenced, all present (%d workers)", len(keys), workers)
	records := make([]ObjectRecord, len(keys))
	var copied atomic.Int64
	err = forEachIndex(ctx, workers, len(keys), func(ctx context.Context, i int) error {
		var err error
		records[i], err = e.copyObject(ctx, keys[i], refs[keys[i]], sizes[i])
		if n := copied.Add(1); n%1000 == 0 {
			e.cfg.log("objects: %d/%d copied", n, len(keys))
		}
		time.Sleep(pause)
		return err
	})
	if err != nil {
		return err
	}
	e.manifest.Objects = append(e.manifest.Objects, records...)
	return nil
}

// copyObject streams one object into its export file, hashing it on the way,
// and checks the byte count against the HEAD size.
func (e *Exporter) copyObject(ctx context.Context, key [2]string, ref ObjectRef, size int64) (ObjectRecord, error) {
	file := filepath.Join("objects", objectFileName(key[0], key[1]))
	f, err := os.OpenFile(filepath.Join(e.cfg.Dir, file), os.O_CREATE|os.O_WRONLY|os.O_TRUNC, 0o644)
	if err != nil {
		return ObjectRecord{}, err
	}
	h := sha256.New()
	n, err := e.objects.CopyTo(ctx, key[0], key[1], io.MultiWriter(f, h))
	if cerr := f.Close(); err == nil {
		err = cerr
	}
	if err != nil {
		return ObjectRecord{}, err
	}
	if n != size {
		return ObjectRecord{}, fmt.Errorf("export: object %s/%s read %d bytes, stat said %d", key[0], key[1], n, size)
	}
	return ObjectRecord{ObjectRef: ref, Size: n, SHA256: hex.EncodeToString(h.Sum(nil)), File: file}, nil
}

// forEachIndex calls fn for 0..n-1 on workers goroutines. The first error
// cancels the context the remaining calls get, no index is handed out after
// it, and it is returned once every running call has ended.
func forEachIndex(ctx context.Context, workers, n int, fn func(ctx context.Context, i int) error) error {
	ctx, cancel := context.WithCancel(ctx)
	defer cancel()
	indexes := make(chan int)
	var (
		wg    sync.WaitGroup
		once  sync.Once
		first error
	)
	for range workers {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for i := range indexes {
				if err := fn(ctx, i); err != nil {
					once.Do(func() { first = err; cancel() })
				}
			}
		}()
	}
feed:
	for i := range n {
		select {
		case indexes <- i:
		case <-ctx.Done():
			break feed
		}
	}
	close(indexes)
	wg.Wait()
	if first != nil {
		return first
	}
	return ctx.Err()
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
