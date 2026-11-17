//
//  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
//
//  Licensed under the Apache License, Version 2.0 (the "License");
//  you may not use this file except in compliance with the License.
//  You may obtain a copy of the License at
//
//      http://www.apache.org/licenses/LICENSE-2.0
//
//  Unless required by applicable law or agreed to in writing, software
//  distributed under the License is distributed on an "AS IS" BASIS,
//  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
//  See the License for the specific language governing permissions and
//  limitations under the License.
//

package dao

import (
	"context"
	"errors"
	"math/rand/v2"
	"time"

	mysqldriver "github.com/go-sql-driver/mysql"
	"go.uber.org/zap"

	"ragflow/internal/common"
)

// IsLockConflict reports MySQL's deadlock (1213, ER_LOCK_DEADLOCK) and lock
// wait timeout (1205, ER_LOCK_WAIT_TIMEOUT). A transaction that returns
// either from its callback is rolled back as a whole, so the request can be
// repeated.
func IsLockConflict(err error) bool {
	var mysqlErr *mysqldriver.MySQLError
	return errors.As(err, &mysqlErr) && (mysqlErr.Number == 1213 || mysqlErr.Number == 1205)
}

// lockConflictAttempts bounds the attempts RetryLockConflicts makes.
const lockConflictAttempts = 3

// RetryLockConflicts runs attempt, one whole transaction, up to three times
// while it fails with a lock conflict, with a short jittered pause between
// attempts; any other error, the last attempt's error and a cancelled context
// end it. what names the transaction in the retry log. Callers retry only a
// transaction whose work outside it is done and idempotent (user delete's row
// transaction, the link transactions).
func RetryLockConflicts(ctx context.Context, what string, attempt func() error) error {
	var err error
	for i := 1; ; i++ {
		if err = attempt(); err == nil || !IsLockConflict(err) || i == lockConflictAttempts {
			return err
		}
		common.Warn("transaction hit a lock conflict; retrying", zap.String("transaction", what), zap.Int("attempt", i), zap.Error(err))
		pause := time.Duration(i)*50*time.Millisecond + rand.N(50*time.Millisecond)
		select {
		case <-ctx.Done():
			return err
		case <-time.After(pause):
		}
	}
}
