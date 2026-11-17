package dao

import (
	"context"
	"errors"
	"testing"

	mysqldriver "github.com/go-sql-driver/mysql"
)

// RetryLockConflicts (code review r1 F1 of handover unit 5; one owner for
// user delete and the link transactions) retries a lock conflict up to three
// attempts and nothing else.
func TestRetryLockConflicts(t *testing.T) {
	deadlock := &mysqldriver.MySQLError{Number: 1213}
	timeout := &mysqldriver.MySQLError{Number: 1205}
	other := errors.New("other failure")
	cancelled, cancel := context.WithCancel(context.Background())
	cancel()
	for _, test := range []struct {
		name     string
		ctx      context.Context
		results  []error
		attempts int
		want     error
	}{
		{name: "success", ctx: context.Background(), results: []error{nil}, attempts: 1},
		{name: "deadlock then success", ctx: context.Background(), results: []error{deadlock, nil}, attempts: 2},
		{name: "lock wait timeout then success", ctx: context.Background(), results: []error{timeout, nil}, attempts: 2},
		{name: "conflict on every attempt", ctx: context.Background(), results: []error{deadlock, deadlock, deadlock, nil}, attempts: 3, want: deadlock},
		{name: "other error", ctx: context.Background(), results: []error{other, nil}, attempts: 1, want: other},
		{name: "cancelled context", ctx: cancelled, results: []error{deadlock, nil}, attempts: 1, want: deadlock},
	} {
		t.Run(test.name, func(t *testing.T) {
			attempts := 0
			err := RetryLockConflicts(test.ctx, "test", func() error {
				attempts++
				return test.results[attempts-1]
			})
			if attempts != test.attempts || !errors.Is(err, test.want) {
				t.Fatalf("attempts %d, err %v; want %d, %v", attempts, err, test.attempts, test.want)
			}
		})
	}
}
