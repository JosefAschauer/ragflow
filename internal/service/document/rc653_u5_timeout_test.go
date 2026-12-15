package document

import (
	"context"
	"errors"
	"sync/atomic"
	"testing"
	"time"
)

// rc653BlockingRestoreEngine fails the toggle's text write and blocks the
// restore's text write until the restore's context is done.
type rc653BlockingRestoreEngine struct {
	*visionStatusEngine
	calls          atomic.Int32
	restoreExpired atomic.Bool
}

func (e *rc653BlockingRestoreEngine) UpdateChunks(ctx context.Context, _ map[string]interface{}, _ map[string]interface{}, _, _ string) error {
	if e.calls.Add(1) == 1 {
		return errors.New("text store down")
	}
	<-ctx.Done()
	e.restoreExpired.Store(true)
	return ctx.Err()
}

// S10e: the store restore's context expires while it blocks; the corrective
// event is already in the backlog, committed with the status restore.
func TestRC653S10e_RestoreContextExpired(t *testing.T) {
	previous := statusRevertTimeout
	statusRevertTimeout = 300 * time.Millisecond
	t.Cleanup(func() { statusRevertTimeout = previous })
	for _, d := range rc653Directions {
		for _, path := range rc653Paths {
			t.Run(path+"_"+d.start+"to"+d.target, func(t *testing.T) {
				rc653Seed(t, d)
				installRC653Scheduler(t)
				engine := &rc653BlockingRestoreEngine{visionStatusEngine: newVisionStatusEngine(t, &visionRecorder{})}
				svc := testDocumentService(t)
				svc.docEngine = engine
				rc653Toggle(t, path, svc, d.target)
				if !engine.restoreExpired.Load() {
					t.Fatal("fixture: the restore context did not expire")
				}
				u7cWantBacklog(t, d.wasNew, d.restored)
			})
		}
	}
}
