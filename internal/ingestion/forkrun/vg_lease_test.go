package forkrun

import (
	"context"
	"errors"
	"os"
	"regexp"
	"strconv"
	"sync/atomic"
	"testing"
	"time"

	"github.com/alicebob/miniredis/v2"

	"ragflow/internal/engine/kvrocks"
)

// withVGKvrocks points the visual-graph keys at a fresh miniredis.
func withVGKvrocks(t *testing.T) *miniredis.Miniredis {
	t.Helper()
	mr := miniredis.RunT(t)
	client, err := kvrocks.NewClient(t.Context(), mr.Addr(), "", 0)
	if err != nil {
		t.Fatal(err)
	}
	previous := vgKvrocks
	t.Cleanup(func() { vgKvrocks = previous })
	vgKvrocks = func() *kvrocks.Client { return client }
	return mr
}

// waitingLock blocks in AcquireWithin until its context ends, unless free.
type waitingLock struct {
	free     bool
	renew    atomic.Bool
	released atomic.Bool
}

func (l *waitingLock) AcquireWithin(ctx context.Context) (bool, error) {
	if l.free {
		return true, nil
	}
	<-ctx.Done()
	return false, ctx.Err()
}
func (l *waitingLock) Renew(context.Context) bool   { return l.renew.Load() }
func (l *waitingLock) Release(context.Context) bool { l.released.Store(true); return true }

func TestHoldSplitWaitEndsWithWaitContext(t *testing.T) {
	waitCtx, cancel := context.WithTimeout(t.Context(), 100*time.Millisecond)
	defer cancel()
	result := make(chan error, 1)
	go func() {
		_, _, err := holdSplit(waitCtx, t.Context(), &waitingLock{}, time.Minute, time.Second)
		result <- err
	}()
	select {
	case err := <-result:
		if !errors.Is(err, context.DeadlineExceeded) {
			t.Fatalf("wait error = %v, want the wait context's deadline", err)
		}
	case <-time.After(2 * time.Second):
		t.Fatal("the wait outlived its wait context")
	}
}

func TestHoldSplitKeepsTheHoldWhenTheWaitContextEnds(t *testing.T) {
	lock := &waitingLock{free: true}
	lock.renew.Store(true)
	waitCtx, cancelWait := context.WithCancel(t.Context())
	held, release, err := holdSplit(waitCtx, t.Context(), lock, 30*time.Millisecond, 10*time.Millisecond)
	if err != nil {
		t.Fatal(err)
	}
	cancelWait()
	time.Sleep(100 * time.Millisecond)
	if held.Err() != nil {
		t.Fatalf("ending the wait context ended the hold: %v", context.Cause(held))
	}
	release()
	if held.Err() == nil || !lock.released.Load() {
		t.Fatal("release must end the hold and release the lock")
	}
}

func TestHoldSplitLostRenewalCancelsTheHold(t *testing.T) {
	lock := &waitingLock{free: true}
	held, release, err := holdSplit(t.Context(), t.Context(), lock, 30*time.Millisecond, 10*time.Millisecond)
	if err != nil {
		t.Fatal(err)
	}
	defer release()
	select {
	case <-held.Done():
	case <-time.After(2 * time.Second):
		t.Fatal("the lost lease never ended the hold")
	}
	if !errors.Is(context.Cause(held), errLeaseLost) || !LeaseLost(held, held.Err()) {
		t.Fatalf("hold cause = %v, want errLeaseLost", context.Cause(held))
	}
}

func TestHoldSplitHoldContextBoundsTheHold(t *testing.T) {
	lock := &waitingLock{free: true}
	lock.renew.Store(true)
	holdCtx, cancelHold := context.WithCancel(t.Context())
	held, release, err := holdSplit(t.Context(), holdCtx, lock, time.Minute, time.Second)
	if err != nil {
		t.Fatal(err)
	}
	defer release()
	cancelHold()
	select {
	case <-held.Done():
	case <-time.After(2 * time.Second):
		t.Fatal("cancelling the hold context left the hold running")
	}
	if LeaseLost(held, held.Err()) {
		t.Fatal("a cancelled hold context is not a lost lease")
	}
}

func TestHoldSplitContentionIsUnavailable(t *testing.T) {
	mr := withVGKvrocks(t)
	if err := mr.Set("forkvg_kb", "other"); err != nil {
		t.Fatal(err)
	}
	lock, err := VGLocks("kb", "me")
	if err != nil {
		t.Fatal(err)
	}
	if _, _, err := holdSplit(t.Context(), t.Context(), lock, RunLeaseTTL, RunLeaseRenew); !errors.Is(err, ErrLeaseUnavailable) {
		t.Fatalf("contended hold = %v, want ErrLeaseUnavailable", err)
	}
}

func TestBumpPendingCountsConcurrentPurges(t *testing.T) {
	mr := withVGKvrocks(t)
	ctx := t.Context()
	pending := func() bool {
		t.Helper()
		got, err := BumpPending(ctx, "kb")
		if err != nil {
			t.Fatal(err)
		}
		return got
	}
	if pending() {
		t.Fatal("an absent key must read as none pending")
	}
	for range 2 {
		if err := RaiseBumpPending(ctx, "kb"); err != nil {
			t.Fatal(err)
		}
	}
	if err := LowerBumpPending(ctx, "kb"); err != nil {
		t.Fatal(err)
	}
	if !pending() {
		t.Fatal("one purge done must not clear the other purge's priority")
	}
	if ttl := mr.TTL("forkvg_bump_pending_kb"); ttl <= 0 {
		t.Fatalf("the remaining count lost its TTL (%v); a dead purge's increment would never lapse", ttl)
	}
	if err := LowerBumpPending(ctx, "kb"); err != nil {
		t.Fatal(err)
	}
	if pending() || mr.Exists("forkvg_bump_pending_kb") {
		t.Fatal("both purges done must leave none pending")
	}
	if err := RaiseBumpPending(ctx, "other"); err != nil {
		t.Fatal(err)
	}
	if pending() {
		t.Fatal("another dataset's purge must not count")
	}
}

func TestBumpPendingIncrementRefreshesTheTTL(t *testing.T) {
	mr := withVGKvrocks(t)
	ctx := t.Context()
	if err := RaiseBumpPending(ctx, "kb"); err != nil {
		t.Fatal(err)
	}
	if ttl := mr.TTL("forkvg_bump_pending_kb"); ttl != 3*time.Minute {
		t.Fatalf("ttl = %v, want 3m", ttl)
	}
	mr.FastForward(2 * time.Minute)
	if err := RaiseBumpPending(ctx, "kb"); err != nil {
		t.Fatal(err)
	}
	if ttl := mr.TTL("forkvg_bump_pending_kb"); ttl != 3*time.Minute {
		t.Fatalf("ttl after the second increment = %v, want 3m", ttl)
	}
}

func TestBumpPendingLapsedCountNeverGoesNegative(t *testing.T) {
	mr := withVGKvrocks(t)
	ctx := t.Context()
	if err := RaiseBumpPending(ctx, "kb"); err != nil {
		t.Fatal(err)
	}
	mr.FastForward(4 * time.Minute)
	if err := LowerBumpPending(ctx, "kb"); err != nil {
		t.Fatal(err)
	}
	if mr.Exists("forkvg_bump_pending_kb") {
		v, _ := mr.Get("forkvg_bump_pending_kb")
		t.Fatalf("a late decrement left the key at %q", v)
	}
	if err := RaiseBumpPending(ctx, "kb"); err != nil {
		t.Fatal(err)
	}
	if got, err := BumpPending(ctx, "kb"); err != nil || !got {
		t.Fatalf("the next purge's increment = %v, %v; want pending", got, err)
	}
}

func TestBumpPendingSurfacesKvrocksErrors(t *testing.T) {
	ctx := t.Context()
	mr := withVGKvrocks(t)
	if err := mr.Set("forkvg_bump_pending_kb", "x"); err != nil {
		t.Fatal(err)
	}
	if _, err := BumpPending(ctx, "kb"); err == nil {
		t.Fatal("a non-count value must be an error")
	}
	mr.Close()
	if err := RaiseBumpPending(ctx, "kb"); err == nil {
		t.Fatal("a failed increment must be an error")
	}
	if err := LowerBumpPending(ctx, "kb"); err == nil {
		t.Fatal("a failed decrement must be an error")
	}
	if got, err := BumpPending(ctx, "kb"); err == nil || got {
		t.Fatalf("a failed read = %v, %v; want an error", got, err)
	}
	for name, client := range map[string]*kvrocks.Client{"nil": nil, "unconnected": {}} {
		vgKvrocks = func() *kvrocks.Client { return client }
		if err := RaiseBumpPending(ctx, "kb"); err == nil {
			t.Fatalf("%s client: increment must be an error", name)
		}
		if err := LowerBumpPending(ctx, "kb"); err == nil {
			t.Fatalf("%s client: decrement must be an error", name)
		}
		if _, err := BumpPending(ctx, "kb"); err == nil {
			t.Fatalf("%s client: read must be an error", name)
		}
		for lockName, factory := range map[string]func(string, string) (Lock, error){
			"lease": VGLocks, "fence": VGFenceLocks, "detach": VGDetachLocks} {
			if _, err := factory("kb", "me"); err == nil {
				t.Fatalf("%s client: %s factory must be an error", name, lockName)
			}
		}
	}
}

func TestVGLockKeysAndTTLs(t *testing.T) {
	mr := withVGKvrocks(t)
	for _, c := range []struct {
		factory func(string, string) (Lock, error)
		key     string
		ttl     time.Duration
	}{
		{VGLocks, "forkvg_kb", RunLeaseTTL},
		{VGFenceLocks, "forkvg_fence_kb", 2 * time.Minute},
		{vgBuildFenceLocks, "forkvg_fence_kb", 2 * time.Minute},
		{VGDetachLocks, "forkvg_detach_kb", RunLeaseTTL},
	} {
		lock, err := c.factory("kb", "me")
		if err != nil {
			t.Fatal(err)
		}
		if ok, err := lock.AcquireWithin(t.Context()); !ok || err != nil {
			t.Fatalf("%s acquire = %v, %v", c.key, ok, err)
		}
		if owner, _ := mr.Get(c.key); owner != "me" {
			t.Fatalf("%s owner = %q", c.key, owner)
		}
		if ttl := mr.TTL(c.key); ttl != c.ttl {
			t.Fatalf("%s ttl = %v, want %v", c.key, ttl, c.ttl)
		}
		mr.Del(c.key)
	}
}

// contendedWait measures how long a contended lock from factory waits under a
// context without a deadline.
func contendedWait(t *testing.T, mr *miniredis.Miniredis, key string, factory func(string, string) (Lock, error)) time.Duration {
	t.Helper()
	if err := mr.Set(key, "other"); err != nil {
		t.Fatal(err)
	}
	lock, err := factory("kb", "me")
	if err != nil {
		t.Fatal(err)
	}
	start := time.Now()
	ok, err := lock.AcquireWithin(context.Background())
	if ok || err != nil {
		t.Fatalf("%s contended acquire = %v, %v; want false, nil", key, ok, err)
	}
	return time.Since(start)
}

func TestVGDetachAndFenceWaitsAreBoundedWithoutACallerDeadline(t *testing.T) {
	if vgDetachWait != 2*time.Minute || vgFenceWait != 2*time.Minute || vgBuildFenceWait != 15*time.Second {
		t.Fatalf("waits = %v detach, %v fence, %v build fence; want 2m, 2m, 15s", vgDetachWait, vgFenceWait, vgBuildFenceWait)
	}
	mr := withVGKvrocks(t)
	previousDetach, previousFence, previousBuild := vgDetachWait, vgFenceWait, vgBuildFenceWait
	t.Cleanup(func() { vgDetachWait, vgFenceWait, vgBuildFenceWait = previousDetach, previousFence, previousBuild })
	vgDetachWait, vgFenceWait, vgBuildFenceWait = 300*time.Millisecond, 300*time.Millisecond, 300*time.Millisecond
	for name, factory := range map[string]func(string, string) (Lock, error){
		"detach": VGDetachLocks, "fence": VGFenceLocks, "build fence": vgBuildFenceLocks} {
		key := "forkvg_fence_kb"
		if name == "detach" {
			key = "forkvg_detach_kb"
		}
		if waited := contendedWait(t, mr, key, factory); waited < 300*time.Millisecond || waited > 2*time.Second {
			t.Fatalf("%s waited %v, want about its 300ms bound", name, waited)
		}
	}
}

// TestVGBuildMutationEndsBeforeTheForkClientGivesUp pins review r1 B-F2: a
// build mutation's fence wait plus its bounded token read and forward stay
// below the fork child's Qdrant client timeout, read from the sidecar source
// (cross-boundary golden), and the forward stays inside the fence lock's TTL.
// Purges keep the 2-minute fence wait.
func TestVGBuildMutationEndsBeforeTheForkClientGivesUp(t *testing.T) {
	raw, err := os.ReadFile("../../../vision_sidecar/canonical_index.py")
	if err != nil {
		t.Fatal(err)
	}
	match := regexp.MustCompile(`(?m)^\s*conn\.timeout = (\d+)\s*$`).FindAllSubmatch(raw, -1)
	if len(match) != 1 {
		t.Fatalf("canonical_index.py: %d conn.timeout assignments, want 1", len(match))
	}
	seconds, err := strconv.Atoi(string(match[0][1]))
	if err != nil {
		t.Fatal(err)
	}
	if client := time.Duration(seconds) * time.Second; client != vgForkClientTimeout {
		t.Fatalf("fork client timeout %v, Go's vgForkClientTimeout %v", client, vgForkClientTimeout)
	}
	if vgBuildFenceWait+vgBuildForwardTimeout >= vgForkClientTimeout {
		t.Fatalf("build fence wait %v + forward %v >= fork client timeout %v", vgBuildFenceWait, vgBuildForwardTimeout,
			vgForkClientTimeout)
	}
	if vgBuildForwardTimeout >= vgFenceTTL || vgFenceWait != 2*time.Minute {
		t.Fatalf("forward %v vs fence TTL %v, purge fence wait %v", vgBuildForwardTimeout, vgFenceTTL, vgFenceWait)
	}
}
