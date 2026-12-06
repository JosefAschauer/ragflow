package service

import (
	"context"
	"errors"
	"fmt"
	"time"

	"go.uber.org/zap"
	"gorm.io/gorm"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/engine"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/pyvalue"
)

// The fork-profile visual-graph sweep (VG design §1, unit plan U11): its own
// goroutine and ticker in the ingestor, started only when
// ingestor.visual_graph_sweep is on. A pass walks the datasets with a fork
// profile from a keyset cursor and runs at most one build at a time; the
// purge, enrichment and marker sweeps run in their own goroutines and are
// never blocked by a build.

// visualGraphBuilder runs one armed dataset build under the build lease's
// context; *forkrun.ProcessSidecar implements it (unit plan U10).
type visualGraphBuilder interface {
	VisualGraph(ctx context.Context, in forkrun.VisualGraphInput) (forkrun.VisualGraphRun, error)
}

// visualGraphWiper is the engine's visual-graph wipe; *qdrant.DocEngine
// implements it.
type visualGraphWiper interface {
	WipeVisualGraph(ctx context.Context, index, kbID string) error
}

// visualGraphSweepInterval paces the visual-graph sweep; tests shorten it.
var visualGraphSweepInterval = 30 * time.Second

const (
	// visualGraphSweepBatch is the datasets one pass reads after the cursor.
	visualGraphSweepBatch = 100
	// visualGraphEndTimeout bounds a terminal write that needs no fence; it
	// runs past the ingestor's cancellation, so a graceful shutdown is
	// recorded before the lease is released (r2 R2-3).
	visualGraphEndTimeout = 10 * time.Second
	// visualGraphPublishTimeout bounds a success's publication (the fence lock's
	// own two-minute wait, then the transaction) and the U6 wipe.
	visualGraphPublishTimeout = 3 * time.Minute
)

// What the sweep did with one dataset.
const (
	vgStepGone          = "gone"           // the dataset has no knowledgebase row (or profile) and no marker
	vgStepOff           = "off"            // the visual graph is off and the dataset has no marker
	vgStepMarkerDeleted = "marker_deleted" // off with the lease free, or the dataset gone: the marker was deleted
	vgStepMarkerKept    = "marker_kept"    // off, but a build holds the lease: the marker stays
	vgStepNotDue        = "not_due"
	vgStepParsing       = "parsing"     // an ingestion task of the dataset is active
	vgStepEnriching     = "enriching"   // an enrichment row of the dataset is queued or running
	vgStepBackfilling   = "backfilling" // an S6 enrichment marker of the dataset is unresolved
	vgStepLeaseHeld     = "lease_held"  // another build holds the dataset's lease
	vgStepFenceBusy     = "fence_busy"  // the fence lock stayed held for its whole wait
	vgStepOpenPurge     = "open_purge"  // a purge of a document of the dataset is open
	vgStepExhausted     = "exhausted"
	vgStepBuilt         = "built" // a build ran; its end is the returned ended
	vgStepError         = "error"
)

// visualGraphSweep is the sweep's state, owned by its goroutine.
type visualGraphSweep struct {
	db      *gorm.DB
	engine  engine.DocEngine
	owner   string // the ingestor id; each attempt's owner extends it
	builder visualGraphBuilder
	// prepare resolves a build's inputs before it is armed
	// (forkrun.Runner.VisualGraphInput).
	prepare func(ctx context.Context, kb *entity.Knowledgebase) (forkrun.VisualGraphInput, error)
	cursor  string
}

// newVisualGraphSweep assembles the sweep from the fork runner: its sidecar
// builds, its store and models resolve the inputs.
func (e *Ingestor) newVisualGraphSweep() (*visualGraphSweep, error) {
	if e.deps.DB == nil || e.deps.Engine == nil {
		return nil, errors.New("fork visual graph: the database and the document engine are required")
	}
	runner, err := e.forkRunner()
	if err != nil {
		return nil, err
	}
	builder, ok := runner.Sidecar.(visualGraphBuilder)
	if !ok {
		return nil, errors.New("fork visual graph: the fork sidecar runs no visual-graph build")
	}
	return &visualGraphSweep{db: e.deps.DB, engine: e.deps.Engine, owner: e.id, builder: builder, prepare: runner.VisualGraphInput}, nil
}

// startForkVisualGraphSweep runs the visual-graph sweep at startup and then on
// its own ticker, only when ingestor.visual_graph_sweep is on.
func (e *Ingestor) startForkVisualGraphSweep() {
	if !e.visualGraphSweep {
		return
	}
	e.forkSweepWg.Add(1)
	go func() {
		defer e.forkSweepWg.Done()
		sweep := e.vgSweep
		next := func() {
			if sweep == nil {
				var err error
				if sweep, err = e.newVisualGraphSweep(); err != nil {
					common.Warn(fmt.Sprintf("fork visual-graph sweep: %v", err))
					return
				}
			}
			sweep.pass(e.ctx)
		}
		next()
		ticker := time.NewTicker(visualGraphSweepInterval)
		defer ticker.Stop()
		for {
			select {
			case <-e.ctx.Done():
				return
			case <-ticker.C:
				next()
			}
		}
	}()
}

// pass handles up to visualGraphSweepBatch datasets after the cursor, one
// build at a time, and moves the cursor ("" once the last dataset was read).
func (s *visualGraphSweep) pass(ctx context.Context) {
	rows, err := visualGraphGateRows(ctx, s.db, s.cursor, "")
	if err != nil {
		if !errors.Is(err, context.Canceled) {
			common.Warn(fmt.Sprintf("fork visual-graph sweep: %v", err))
		}
		return
	}
	s.cursor = ""
	if len(rows) == visualGraphSweepBatch {
		s.cursor = rows[len(rows)-1].KbID
	}
	for _, row := range rows {
		if ctx.Err() != nil {
			return
		}
		step, ended, err := s.dataset(ctx, row)
		switch {
		case err != nil && !errors.Is(err, context.Canceled):
			common.Warn("fork visual-graph sweep: the dataset stays due (retried next pass)", zap.String("kb_id", row.KbID),
				zap.String("step", step), zap.Error(err))
		case step == vgStepOpenPurge:
			common.Info("fork visual-graph build waits: a purge of the dataset is open", zap.String("kb_id", row.KbID))
		case step == vgStepExhausted:
			common.Warn("fork visual-graph build attempts exhausted; the dataset is not built until new evidence (a marker or a completed parse)",
				zap.String("kb_id", row.KbID))
		case step == vgStepBuilt:
			common.Info("fork visual-graph build ended", zap.String("kb_id", row.KbID), zap.String("ended", ended))
		}
	}
}

// visualGraphGateRow is one dataset's gate: its fork profile's parser_config,
// whether its knowledgebase row exists, whether it has a due marker, and the
// three conditions that hold a build back.
type visualGraphGateRow struct {
	KbID         string         `gorm:"column:kb_id"`
	ParserConfig entity.JSONMap `gorm:"column:parser_config"`
	KbRow        *string        `gorm:"column:kb_row"`
	HasMarker    bool           `gorm:"column:has_marker"`
	Parsing      bool           `gorm:"column:parsing"`
	Enriching    bool           `gorm:"column:enriching"`
	Backfilling  bool           `gorm:"column:backfilling"`
}

// visualGraphGateSQL reads the gate of the datasets with a fork profile:
// parsing is an ingestion task of the dataset in a non-terminal status;
// enriching is an enrichment row of one of its documents that is queued
// (progress 0) or running (0 < progress < 1); backfilling is an unresolved
// S6 marker (the marker row exists until it is resolved). Enrichment rows and
// S6 markers are document rows, joined to the dataset through document.kb_id.
const visualGraphGateSQL = `SELECT p.kb_id AS kb_id, p.parser_config AS parser_config, kb.id AS kb_row,
	EXISTS (SELECT 1 FROM task m WHERE m.doc_id = p.kb_id AND m.task_type = ?) AS has_marker,
	EXISTS (SELECT 1 FROM ingestion_task it WHERE it.dataset_id = p.kb_id AND it.status IN ?) AS parsing,
	EXISTS (SELECT 1 FROM task e JOIN document ed ON ed.id = e.doc_id
		WHERE ed.kb_id = p.kb_id AND e.task_type = ? AND e.progress >= 0 AND e.progress < 1) AS enriching,
	EXISTS (SELECT 1 FROM task b JOIN document bd ON bd.id = b.doc_id WHERE bd.kb_id = p.kb_id AND b.task_type = ?) AS backfilling
	FROM fork_dataset_profile p LEFT JOIN knowledgebase kb ON kb.id = p.kb_id`

// visualGraphGateRows reads the gate of up to visualGraphSweepBatch datasets
// after the cursor, in kb_id order, or of kbID alone when it is set.
func visualGraphGateRows(ctx context.Context, db *gorm.DB, after, kbID string) ([]visualGraphGateRow, error) {
	args := []any{dao.VisualGraphDueTaskType, common.ActiveTaskStatuses, forkrun.EnrichmentTaskType, forkrun.EnrichmentBackfillTaskType}
	query := visualGraphGateSQL
	if kbID != "" {
		query += ` WHERE p.kb_id = ?`
		args = append(args, kbID)
	} else {
		query += ` WHERE p.kb_id > ? ORDER BY p.kb_id LIMIT ?`
		args = append(args, after, visualGraphSweepBatch)
	}
	var rows []visualGraphGateRow
	err := db.WithContext(ctx).Raw(query, args...).Scan(&rows).Error
	return rows, err
}

// visualGraphOn is the fork's master gate: parser_config.visual_graph_enabled
// truthy, as Python reads it.
func visualGraphOn(config entity.JSONMap) bool {
	value := config["visual_graph_enabled"]
	if m, ok := value.(map[string]any); ok {
		return len(m) > 0
	}
	return pyvalue.Truthy(value)
}

// blocked is the first gate condition that holds the dataset's build back.
func (row visualGraphGateRow) blocked() string {
	switch {
	case row.Parsing:
		return vgStepParsing
	case row.Enriching:
		return vgStepEnriching
	case row.Backfilling:
		return vgStepBackfilling
	}
	return ""
}

// dataset runs the gate for one dataset (VG design §1): a gone dataset's
// marker is deleted; a dataset with the visual graph off has its marker
// deleted while no build holds its lease; otherwise it must be due, with no
// parse, enrichment row or S6 marker in flight, and its lease must be free.
// The build then runs under that lease.
func (s *visualGraphSweep) dataset(ctx context.Context, row visualGraphGateRow) (string, string, error) {
	if row.KbRow == nil {
		if !row.HasMarker {
			return vgStepGone, "", nil
		}
		if err := s.deleteMarker(ctx, row.KbID); err != nil {
			return vgStepError, "", err
		}
		return vgStepMarkerDeleted, "", nil
	}
	if !visualGraphOn(row.ParserConfig) {
		if !row.HasMarker {
			return vgStepOff, "", nil
		}
		return s.deleteOffMarker(ctx, row.KbID)
	}
	due, err := dao.Due(ctx, s.db, row.KbID)
	if err != nil {
		return vgStepError, "", err
	}
	if !due {
		return vgStepNotDue, "", nil
	}
	if step := row.blocked(); step != "" {
		return step, "", nil
	}
	owner := fmt.Sprintf("%s:vg:%d", s.owner, time.Now().UnixNano())
	held, release, err := s.holdLease(ctx, row.KbID, owner)
	if errors.Is(err, forkrun.ErrLeaseUnavailable) {
		return vgStepLeaseHeld, "", nil
	}
	if err != nil {
		return vgStepError, "", err
	}
	defer release()
	return s.build(held, row.KbID, owner)
}

func (s *visualGraphSweep) holdLease(ctx context.Context, kbID, owner string) (context.Context, func(), error) {
	lock, err := forkrun.VGLocks(kbID, owner)
	if err != nil {
		return nil, nil, err
	}
	return forkrun.HoldLease(ctx, lock, forkrun.RunLeaseTTL, forkrun.RunLeaseRenew)
}

func (s *visualGraphSweep) deleteMarker(ctx context.Context, kbID string) error {
	return s.db.WithContext(ctx).Transaction(func(tx *gorm.DB) error { return dao.DeleteVisualGraphMarker(ctx, tx, kbID) })
}

// deleteOffMarker deletes the marker of a dataset whose visual graph is off,
// under its lease: a build that is still running (the flag is read at the
// gate only) keeps the marker.
func (s *visualGraphSweep) deleteOffMarker(ctx context.Context, kbID string) (string, string, error) {
	_, release, err := s.holdLease(ctx, kbID, fmt.Sprintf("%s:vg-off:%d", s.owner, time.Now().UnixNano()))
	if errors.Is(err, forkrun.ErrLeaseUnavailable) {
		return vgStepMarkerKept, "", nil
	}
	if err != nil {
		return vgStepError, "", err
	}
	defer release()
	if err := s.deleteMarker(ctx, kbID); err != nil {
		return vgStepError, "", err
	}
	return vgStepMarkerDeleted, "", nil
}

// build runs under the dataset's lease. The gate is read again under it (a
// build on another ingestor may have just published, or a parse started);
// the inputs are resolved; the snapshot arms the build row; the build runs
// and its outcome is written (end).
func (s *visualGraphSweep) build(held context.Context, kbID, owner string) (string, string, error) {
	rows, err := visualGraphGateRows(held, s.db, "", kbID)
	if err != nil {
		return vgStepError, "", err
	}
	if len(rows) == 0 || rows[0].KbRow == nil {
		return vgStepGone, "", nil
	}
	if !visualGraphOn(rows[0].ParserConfig) {
		return vgStepOff, "", nil
	}
	if due, err := dao.Due(held, s.db, kbID); err != nil || !due {
		return vgStepNotDue, "", err
	}
	if step := rows[0].blocked(); step != "" {
		return step, "", nil
	}
	var kbs []entity.Knowledgebase
	if err := s.db.WithContext(held).Where("id = ?", kbID).Limit(1).Find(&kbs).Error; err != nil {
		return vgStepError, "", err
	}
	if len(kbs) == 0 {
		return vgStepGone, "", nil
	}
	kb := &kbs[0]
	in, err := s.prepare(held, kb)
	if err != nil {
		return vgStepError, "", fmt.Errorf("visual graph inputs: %w", err)
	}
	step, err := s.snapshot(held, kbID, owner, &in)
	if step != "" || err != nil {
		return step, "", err
	}
	in.BuildID, in.DB, in.Engine = dao.VisualGraphBuildID(kbID), s.db, s.engine
	run, runErr := s.builder.VisualGraph(held, in)
	if runErr != nil {
		common.Info("fork visual-graph build did not succeed", zap.String("kb_id", kbID), zap.String("outcome", string(run.Outcome)),
			zap.Error(runErr))
	}
	ended := s.end(held, kb, owner, run)
	return vgStepBuilt, ended, nil
}

// snapshot arms the build (VG design §10 (1), §10.1 row 4): under the fence
// lock, in a transaction opened only once the lock is held (so it sees every
// purge's bump and purge-open row committed before the purge released the
// fence), no purge of the dataset may be open; then the purge token, the
// dataset's documents and snapshot_ms are read and the build row armed. The
// step is "" when the build was armed. An exhausted arm commits its count.
func (s *visualGraphSweep) snapshot(ctx context.Context, kbID, owner string, in *forkrun.VisualGraphInput) (string, error) {
	fence, err := forkrun.VGFenceLocks(kbID, owner)
	if err != nil {
		return vgStepError, err
	}
	acquired, err := fence.AcquireWithin(ctx)
	if err != nil {
		return vgStepError, fmt.Errorf("visual graph fence: %w", err)
	}
	if !acquired {
		return vgStepFenceBusy, nil
	}
	defer fence.Release(context.WithoutCancel(ctx))
	step := ""
	err = forkrun.FencedTransaction(ctx, s.db, func(ctx context.Context, tx *gorm.DB) error {
		open, err := dao.OpenPurges(ctx, tx, kbID)
		if err != nil {
			return err
		}
		if len(open) > 0 {
			step = vgStepOpenPurge
			return nil
		}
		token, exists, err := dao.ReadFence(ctx, tx, kbID)
		if err != nil {
			return err
		}
		if !exists {
			step = vgStepGone
			return nil
		}
		var docs []string
		if err := tx.WithContext(ctx).Model(&entity.Document{}).Where("kb_id = ?", kbID).Order("id").Pluck("id", &docs).Error; err != nil {
			return err
		}
		err = dao.ArmBuild(ctx, tx, kbID, token, time.Now().UnixMilli(), owner, in.VisionGeneration)
		if errors.Is(err, dao.ErrBuildExhausted) {
			step = vgStepExhausted
			return nil
		}
		in.Token, in.Documents = token, docs
		return err
	})
	if err != nil {
		return vgStepError, err
	}
	return step, nil
}

// end writes the build's outcome on its build row and returns the "ended"
// written ("" when nothing was written). Lease lost: nothing (another holder
// may be writing; the next arm counts it). Success: under the fence lock, in a
// transaction opened after it, so EndBuild's publication fence sees every bump
// committed before. Every other outcome (shutdown included) is written without
// the fence on a context that outlives the ingestor's cancellation. A
// superseded end of a dataset whose row is gone wipes its vg1 rows (U6 rule:
// nothing else removes a graph a build wrote before the dataset delete).
func (s *visualGraphSweep) end(held context.Context, kb *entity.Knowledgebase, owner string, run forkrun.VisualGraphRun) string {
	kbID := kb.ID
	var (
		ended string
		err   error
	)
	switch run.Outcome {
	case forkrun.VisualGraphLeaseLost:
		common.Warn("fork visual-graph build lost its lease; no end is written, the next arm counts it", zap.String("kb_id", kbID))
		return ""
	case forkrun.VisualGraphSuccess:
		ctx, cancel := context.WithTimeout(context.WithoutCancel(held), visualGraphPublishTimeout)
		defer cancel()
		ended, err = s.publish(ctx, kbID, owner)
	default:
		want, progress := dao.VisualGraphEndedFailed, -1.0
		switch run.Outcome {
		case forkrun.VisualGraphSuperseded:
			want = dao.VisualGraphEndedSuperseded
		case forkrun.VisualGraphContended:
			want = dao.VisualGraphEndedContended
		case forkrun.VisualGraphShutdown:
			want = dao.VisualGraphEndedShutdown
		}
		ctx, cancel := context.WithTimeout(context.WithoutCancel(held), visualGraphEndTimeout)
		defer cancel()
		err = s.db.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
			var err error
			ended, err = dao.EndBuild(ctx, tx, kbID, owner, want, progress)
			return err
		})
	}
	switch {
	case errors.Is(err, dao.ErrBuildRowChanged):
		common.Warn("fork visual-graph build row changed before its end was written (re-armed or deleted)", zap.String("kb_id", kbID),
			zap.String("outcome", string(run.Outcome)))
		return ""
	case err != nil:
		common.Warn("fork visual-graph build end not written; the row stays armed and the next arm counts it", zap.String("kb_id", kbID),
			zap.String("outcome", string(run.Outcome)), zap.Error(err))
		return ""
	}
	if ended == dao.VisualGraphEndedSuperseded {
		s.wipeIfGone(held, kb)
	}
	return ended
}

// publish writes a success under the fence lock, in a new transaction.
func (s *visualGraphSweep) publish(ctx context.Context, kbID, owner string) (string, error) {
	fence, err := forkrun.VGFenceLocks(kbID, owner+":end")
	if err != nil {
		return "", err
	}
	acquired, err := fence.AcquireWithin(ctx)
	if err != nil {
		return "", fmt.Errorf("visual graph fence: %w", err)
	}
	if !acquired {
		return "", fmt.Errorf("visual graph fence of dataset %s: %w", kbID, forkrun.ErrLeaseUnavailable)
	}
	defer fence.Release(context.WithoutCancel(ctx))
	var ended string
	err = forkrun.FencedTransaction(ctx, s.db, func(ctx context.Context, tx *gorm.DB) error {
		var err error
		ended, err = dao.EndBuild(ctx, tx, kbID, owner, dao.VisualGraphEndedSuccess, 1)
		return err
	})
	return ended, err
}

// wipeIfGone wipes the dataset's vg1 rows (verified 0 by the engine) when its
// knowledgebase row is gone.
func (s *visualGraphSweep) wipeIfGone(held context.Context, kb *entity.Knowledgebase) {
	ctx, cancel := context.WithTimeout(context.WithoutCancel(held), visualGraphPublishTimeout)
	defer cancel()
	exists := true
	if err := s.db.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		var err error
		_, exists, err = dao.ReadFence(ctx, tx, kb.ID)
		return err
	}); err != nil {
		common.Warn("fork visual-graph: the dataset row could not be read after a superseded build", zap.String("kb_id", kb.ID), zap.Error(err))
		return
	}
	if exists {
		return
	}
	wiper, ok := s.engine.(visualGraphWiper)
	if !ok {
		common.Warn("fork visual-graph: the engine has no visual-graph wipe; the deleted dataset's graph rows stay", zap.String("kb_id", kb.ID))
		return
	}
	if err := wiper.WipeVisualGraph(ctx, forkrun.TenantCollection(kb.TenantID), kb.ID); err != nil {
		common.Warn("fork visual-graph: wipe of a deleted dataset's graph failed", zap.String("kb_id", kb.ID), zap.Error(err))
	}
}
