package kvrocks

import (
	"context"
	"errors"
	"time"

	"github.com/redis/go-redis/v9"
)

// counterAddScript adds ARGV[1] to KEYS[1] in one step. An increment sets the
// TTL (ARGV[2] ms), so a count whose writer died lapses; a result at or below
// zero deletes the key, so a decrement that arrives after the key lapsed never
// leaves a negative count that would hide the next increment.
var counterAddScript = redis.NewScript(`
local v = redis.call("INCRBY", KEYS[1], ARGV[1])
if v <= 0 then
	redis.call("DEL", KEYS[1])
	return 0
end
if tonumber(ARGV[1]) > 0 then
	redis.call("PEXPIRE", KEYS[1], ARGV[2])
end
return v
`)

// AddCounter adds delta to the counter at key and returns the new count (0 once
// the key is gone). A positive delta refreshes the key's TTL to ttl. Kvrocks
// errors are returned, and a client without a connection is an error.
func (r *Client) AddCounter(ctx context.Context, key string, delta int64, ttl time.Duration) (int64, error) {
	if r == nil || r.client == nil {
		return 0, errors.New("kvrocks: no client for the counter")
	}
	return counterAddScript.Run(ctx, r.client, []string{key}, delta, ttl.Milliseconds()).Int64()
}
