package dao

import (
	"fmt"
	"strings"
	"testing"
	"unicode/utf8"

	mysqldriver "github.com/go-sql-driver/mysql"
)

func TestMigrateLockNameFitsAndNeverSharesAPrefix(t *testing.T) {
	if got := migrateLockName("ragflow_go"); got != "ragflow_migrate:ragflow_go" {
		t.Fatalf("short name = %q", got)
	}
	shared := strings.Repeat("a", 60)
	first, second := migrateLockName(shared+"_one"), migrateLockName(shared+"_two")
	if first == second {
		t.Fatalf("two long names share the lock %q", first)
	}
	for _, name := range []string{first, second, migrateLockName(strings.Repeat("é", 60))} {
		if n := utf8.RuneCountInString(name); n > 64 || !utf8.ValidString(name) || !strings.HasPrefix(name, "ragflow_migrate:") {
			t.Fatalf("lock name %q: %d characters", name, n)
		}
	}
	exact := strings.Repeat("b", 64-len("ragflow_migrate:"))
	if got := migrateLockName(exact); got != "ragflow_migrate:"+exact {
		t.Fatalf("a name of exactly 64 characters is kept: %q", got)
	}
}

func TestAddColumnAcceptsAConcurrentlyAddedColumn(t *testing.T) {
	if !isDuplicateColumnErr(fmt.Errorf("alter: %w", &mysqldriver.MySQLError{Number: 1060, Message: "Duplicate column name 'parser_ids'"})) {
		t.Fatal("1060 must count as the column already added")
	}
	for _, err := range []error{&mysqldriver.MySQLError{Number: 1062}, fmt.Errorf("Duplicate column name")} {
		if isDuplicateColumnErr(err) {
			t.Fatalf("%v is not 1060", err)
		}
	}
}
