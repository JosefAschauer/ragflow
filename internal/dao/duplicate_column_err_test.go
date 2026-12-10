package dao

import (
	"errors"
	"fmt"
	"testing"

	mysqldriver "github.com/go-sql-driver/mysql"
)

// TestDuplicateColumnErrIsMySQL1060 pins the one 1060 classifier every
// ADD COLUMN migration uses: the driver's error number, never its text.
func TestDuplicateColumnErrIsMySQL1060(t *testing.T) {
	if !isDuplicateColumnErr(fmt.Errorf("alter: %w", &mysqldriver.MySQLError{Number: 1060, Message: "Duplicate column name 'parser_ids'"})) {
		t.Fatal("1060 must count as the column already added")
	}
	for _, err := range []error{
		nil,
		&mysqldriver.MySQLError{Number: 1062},
		fmt.Errorf("Duplicate column name"),
		errors.New("Error 1060 (42S21): Duplicate column name 'parser_ids'"),
	} {
		if isDuplicateColumnErr(err) {
			t.Fatalf("%v is not 1060", err)
		}
	}
}
