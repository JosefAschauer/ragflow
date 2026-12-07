//
// Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//      http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.
//

package testutil

import (
	"context"
	"database/sql"
	"strings"
	"sync"
	"testing"

	"gorm.io/gorm"
)

// CancelAtCommit calls cancel right after the commit of the first
// transaction on db that ran a statement starting with marker, so a test can
// cancel a request exactly between a transaction and the work after it.
func CancelAtCommit(t *testing.T, db *gorm.DB, marker string, cancel context.CancelFunc) {
	t.Helper()
	sqlDB, err := db.DB()
	if err != nil {
		t.Fatal(err)
	}
	pool := &commitCancelPool{DB: sqlDB, marker: marker, cancel: cancel}
	db.ConnPool, db.Statement.ConnPool = pool, pool
}

type commitCancelPool struct {
	*sql.DB
	marker string
	cancel context.CancelFunc
	once   sync.Once
}

func (p *commitCancelPool) BeginTx(ctx context.Context, opts *sql.TxOptions) (gorm.ConnPool, error) {
	tx, err := p.DB.BeginTx(ctx, opts)
	if err != nil {
		return nil, err
	}
	return &commitCancelTx{Tx: tx, pool: p}, nil
}

func (p *commitCancelPool) GetDBConn() (*sql.DB, error) { return p.DB, nil }

type commitCancelTx struct {
	*sql.Tx
	pool   *commitCancelPool
	marked bool
}

func (tx *commitCancelTx) ExecContext(ctx context.Context, query string, args ...any) (sql.Result, error) {
	if strings.HasPrefix(query, tx.pool.marker) {
		tx.marked = true
	}
	return tx.Tx.ExecContext(ctx, query, args...)
}

func (tx *commitCancelTx) Commit() error {
	err := tx.Tx.Commit()
	if err == nil && tx.marked {
		tx.pool.once.Do(tx.pool.cancel)
	}
	return err
}
