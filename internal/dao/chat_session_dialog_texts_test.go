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
	"reflect"
	"strings"
	"testing"

	"gorm.io/driver/mysql"
	"gorm.io/gorm"

	"ragflow/internal/common"
)

// TestGetDialogWithColumnTextsSQLOnMySQL (RC-250 P3) pins the read's SQL on
// the MySQL dialect (a dry run, no server): one statement, GetDialogByID's
// table, bound filter, order and limit, with the four column texts selected
// beside the row.
func TestGetDialogWithColumnTextsSQLOnMySQL(t *testing.T) {
	db, err := gorm.Open(mysql.New(mysql.Config{DSN: "u:p@tcp(127.0.0.1:1)/ragflow", SkipInitializeWithVersion: true}),
		&gorm.Config{DryRun: true, DisableAutomaticPing: true})
	if err != nil {
		t.Fatal(err)
	}
	type statement struct {
		sql  string
		vars []interface{}
	}
	var statements []statement
	if err := db.Callback().Query().After("gorm:query").Register("test:sql", func(tx *gorm.DB) {
		statements = append(statements, statement{tx.Statement.SQL.String(), tx.Statement.Vars})
	}); err != nil {
		t.Fatal(err)
	}
	dao := NewChatSessionDAO()
	_, _, _ = dao.GetDialogWithColumnTexts(context.Background(), db, "chat-1")
	if len(statements) != 1 {
		t.Fatalf("statements %q; want one", statements)
	}
	read := statements[0]
	want := "SELECT dialog.*, prompt_config AS prompt_config_text, llm_setting AS llm_setting_text, " +
		"meta_data_filter AS meta_data_filter_text, kb_ids AS kb_ids_text FROM `dialog` WHERE id = ? AND status = ? " +
		"ORDER BY `dialog`.`id` LIMIT ?"
	if read.sql != want {
		t.Errorf("sql\n got %s\nwant %s", read.sql, want)
	}
	if len(read.vars) < 2 || !reflect.DeepEqual(read.vars[:2], []interface{}{"chat-1", common.StatusDialogValid}) {
		t.Errorf("vars %v; want the id and the valid status bound", read.vars)
	}
	// The same FROM/WHERE/ORDER/LIMIT as the plain dialog read.
	_, _ = dao.GetDialogByID(context.Background(), db, "chat-1")
	if len(statements) != 2 {
		t.Fatalf("statements %q; want the plain read too", statements)
	}
	tail := func(sql string) string { return sql[strings.Index(sql, " FROM "):] }
	if tail(read.sql) != tail(statements[1].sql) || !reflect.DeepEqual(read.vars, statements[1].vars) {
		t.Errorf("filter differs from GetDialogByID:\n %s %v\n %s %v", read.sql, read.vars, statements[1].sql, statements[1].vars)
	}
}
