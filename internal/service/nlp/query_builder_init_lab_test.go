package nlp

import (
	"fmt"
	"os"
	"os/exec"
	"reflect"
	"slices"
	"strings"
	"testing"
)

const (
	initQueryBuilderChildEnv = "RAGFLOW_NLP_INIT_QUERY_BUILDER_CHILD"
	initQueryBuilderChildOK  = "init-query-builder-child-ok"
)

// The global builder that retrieval reads through GetQueryBuilder is built by
// InitQueryBuilder, not by NewQueryBuilder. Its query fields must carry the
// title boosts title_tks^10 and title_sm_tks^5 and equal NewQueryBuilder's
// list. The ^10/^5 values are a recorded divergence until the boost unit
// changes them on purpose.
//
// InitQueryBuilder runs under a package sync.Once and other tests in this
// package replace globalQueryBuilder, so the check runs in a child process of
// this test binary; the parent never touches the global.
func TestInitQueryBuilderGlobalQueryFields(t *testing.T) {
	if os.Getenv(initQueryBuilderChildEnv) == "1" {
		checkInitQueryBuilderGlobalQueryFields(t)
		return
	}
	cmd := exec.Command(os.Args[0], "-test.run=^TestInitQueryBuilderGlobalQueryFields$", "-test.count=1")
	cmd.Env = append(os.Environ(), initQueryBuilderChildEnv+"=1")
	out, err := cmd.CombinedOutput()
	if err != nil {
		t.Fatalf("child process failed: %v\n%s", err, out)
	}
	if !strings.Contains(string(out), initQueryBuilderChildOK) {
		t.Fatalf("child process did not run the check:\n%s", out)
	}
}

func checkInitQueryBuilderGlobalQueryFields(t *testing.T) {
	if GetQueryBuilder() != nil {
		t.Fatal("global query builder set before InitQueryBuilder in the child")
	}
	if err := InitQueryBuilder(""); err != nil {
		t.Fatalf("InitQueryBuilder: %v", err)
	}
	qb := GetQueryBuilder()
	if qb == nil {
		t.Fatal("GetQueryBuilder returned nil after InitQueryBuilder")
	}
	for _, field := range []string{"title_tks^10", "title_sm_tks^5"} {
		if !slices.Contains(qb.queryFields, field) {
			t.Errorf("global query fields %v lack %q", qb.queryFields, field)
		}
	}
	if want := NewQueryBuilder().queryFields; !reflect.DeepEqual(qb.queryFields, want) {
		t.Errorf("global query fields %v differ from NewQueryBuilder's %v", qb.queryFields, want)
	}
	if !t.Failed() {
		fmt.Println(initQueryBuilderChildOK)
	}
}
