package kvrocks

import (
	"context"
	"errors"
	"testing"
	"time"

	"github.com/alicebob/miniredis/v2"
	"github.com/redis/go-redis/v9"
)

func newLockTestClient(t *testing.T) (*Client, *miniredis.Miniredis) {
	t.Helper()
	mr, err := miniredis.Run()
	if err != nil {
		t.Fatalf("miniredis: %v", err)
	}
	t.Cleanup(mr.Close)
	rdb := redis.NewClient(&redis.Options{Addr: mr.Addr()})
	t.Cleanup(func() { _ = rdb.Close() })
	return &Client{client: rdb, luaDeleteIfEqual: redis.NewScript(luaDeleteIfEqualScript),
		luaRenewIfEqual: redis.NewScript(luaRenewIfEqualScript)}, mr
}

func TestAcquireWithinWaitsForReleaseThenAcquires(t *testing.T) {
	c, _ := newLockTestClient(t)
	ctx := t.Context()
	first := c.NewLock("doc_metadata_d", "a", time.Minute, time.Second)
	second := c.NewLock("doc_metadata_d", "b", time.Minute, 2*time.Second)
	if ok, err := first.AcquireWithin(ctx); !ok || err != nil {
		t.Fatalf("first acquire = %v, %v", ok, err)
	}
	go func() {
		time.Sleep(250 * time.Millisecond)
		first.Release(context.Background())
	}()
	start := time.Now()
	if ok, err := second.AcquireWithin(ctx); !ok || err != nil {
		t.Fatalf("second acquire = %v, %v", ok, err)
	}
	if waited := time.Since(start); waited < 200*time.Millisecond {
		t.Fatalf("second acquired without waiting (%v)", waited)
	}
}

func TestAcquireWithinTimesOutUnderContention(t *testing.T) {
	c, _ := newLockTestClient(t)
	held := c.NewLock("k", "a", time.Minute, 0)
	if ok, _ := held.AcquireWithin(t.Context()); !ok {
		t.Fatal("setup acquire failed")
	}
	start := time.Now()
	ok, err := c.NewLock("k", "b", time.Minute, 300*time.Millisecond).AcquireWithin(t.Context())
	if ok || err != nil {
		t.Fatalf("contended acquire = %v, %v; want false, nil", ok, err)
	}
	if waited := time.Since(start); waited < 300*time.Millisecond || waited > 2*time.Second {
		t.Fatalf("waited %v, want about the blocking timeout", waited)
	}
}

func TestAcquireWithinHonoursCancellationAndReportsUnavailable(t *testing.T) {
	c, _ := newLockTestClient(t)
	if ok, _ := c.NewLock("k", "a", time.Minute, 0).AcquireWithin(t.Context()); !ok {
		t.Fatal("setup acquire failed")
	}
	ctx, cancel := context.WithTimeout(t.Context(), 150*time.Millisecond)
	defer cancel()
	if ok, err := c.NewLock("k", "b", time.Minute, time.Minute).AcquireWithin(ctx); ok || !errors.Is(err, context.DeadlineExceeded) {
		t.Fatalf("cancelled acquire = %v, %v", ok, err)
	}
	var nilClient *Client
	if ok, err := nilClient.NewLock("k", "c", time.Minute, time.Second).AcquireWithin(t.Context()); ok || !errors.Is(err, ErrLockUnavailable) {
		t.Fatalf("nil client acquire = %v, %v", ok, err)
	}
	broken, mr := newLockTestClient(t)
	mr.Close()
	if ok, err := broken.NewLock("k", "d", time.Minute, time.Second).AcquireWithin(t.Context()); ok || err == nil {
		t.Fatalf("broken server acquire = %v, %v; want an error", ok, err)
	}
}

func TestRenewAndOwnedAreTokenChecked(t *testing.T) {
	c, mr := newLockTestClient(t)
	ctx := t.Context()
	owner := c.NewLock("k", "a", 60*time.Second, 0)
	other := c.NewLock("k", "b", 60*time.Second, 0)
	if ok, _ := owner.AcquireWithin(ctx); !ok {
		t.Fatal("acquire failed")
	}
	mr.FastForward(50 * time.Second)
	if !owner.Renew(ctx) || !owner.Owned(ctx) {
		t.Fatal("owner must renew and own")
	}
	if ttl := mr.TTL("k"); ttl != 60*time.Second {
		t.Fatalf("ttl after renew = %v, want 60s", ttl)
	}
	if other.Renew(ctx) || other.Owned(ctx) {
		t.Fatal("a different token must neither renew nor own")
	}
	mr.FastForward(61 * time.Second)
	if owner.Renew(ctx) || owner.Owned(ctx) {
		t.Fatal("an expired lease must not renew or own")
	}
}
