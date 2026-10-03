//go:build integration

package kvrocks

import (
	"os"
	"strings"
	"testing"
	"time"

	"github.com/google/uuid"
	"github.com/redis/go-redis/v9"
)

// TestDistributedLockAgainstKvrocks runs the metadata-lock primitives against a
// real Kvrocks: KVROCKS_LOCK_TEST_ADDR (host:port) and, when the server needs
// auth, KVROCKS_LOCK_TEST_PASSWORD_FILE. It writes only one random lock key.
func TestDistributedLockAgainstKvrocks(t *testing.T) {
	addr := os.Getenv("KVROCKS_LOCK_TEST_ADDR")
	if addr == "" {
		t.Skip("KVROCKS_LOCK_TEST_ADDR not set")
	}
	password := ""
	if path := os.Getenv("KVROCKS_LOCK_TEST_PASSWORD_FILE"); path != "" {
		raw, err := os.ReadFile(path)
		if err != nil {
			t.Fatalf("read password file: %v", err)
		}
		password = strings.TrimSpace(string(raw))
	}
	rdb := redis.NewClient(&redis.Options{Addr: addr, Password: password})
	t.Cleanup(func() { _ = rdb.Close() })
	c := &Client{client: rdb, luaDeleteIfEqual: redis.NewScript(luaDeleteIfEqualScript),
		luaRenewIfEqual: redis.NewScript(luaRenewIfEqualScript)}
	ctx := t.Context()
	key := "lock_integration_" + uuid.NewString()
	t.Cleanup(func() { _ = rdb.Del(ctx, key).Err() })

	owner := c.NewLock(key, "", 3*time.Second, 0)
	other := c.NewLock(key, "", 3*time.Second, 400*time.Millisecond)
	if ok, err := owner.AcquireWithin(ctx); !ok || err != nil {
		t.Fatalf("owner acquire = %v, %v", ok, err)
	}
	if ok, err := other.AcquireWithin(ctx); ok || err != nil {
		t.Fatalf("contended acquire = %v, %v; want false, nil", ok, err)
	}
	time.Sleep(1500 * time.Millisecond)
	if !owner.Renew(ctx) || !owner.Owned(ctx) {
		t.Fatal("owner must renew and own")
	}
	if ttl := rdb.PTTL(ctx, key).Val(); ttl < 2500*time.Millisecond {
		t.Fatalf("ttl after renew = %v, want reset to ~3s", ttl)
	}
	if other.Renew(ctx) || other.Owned(ctx) || other.Release(ctx) {
		t.Fatal("a foreign token must not renew, own or release")
	}
	if !owner.Release(ctx) {
		t.Fatal("owner release failed")
	}
	if ok, err := other.AcquireWithin(ctx); !ok || err != nil {
		t.Fatalf("acquire after release = %v, %v", ok, err)
	}
	time.Sleep(3500 * time.Millisecond)
	if other.Renew(ctx) || other.Owned(ctx) {
		t.Fatal("an expired lease must not renew or own")
	}
}
