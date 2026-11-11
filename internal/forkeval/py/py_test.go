package py

import (
	"bufio"
	"math/big"
	"os"
	"strconv"
	"testing"

	"ragflow/internal/pyvalue"
)

func loads(t *testing.T, text string) any {
	t.Helper()
	v, err := pyvalue.JSONLoads(text, 64, pyvalue.SurrogatePass)
	if err != nil {
		t.Fatalf("JSONLoads(%s): %v", text, err)
	}
	return v
}

// TestPythonSemantics pins Iter, Get, Int, Contains, Slice, StrOr and Exc.Repr
// against CPython 3.13.11 (the lab runtime): each line of
// testdata/cpython_py.jsonl is {op, input, extra, value | exc} as CPython
// printed it (wp9_mutation.md U6 records the command).
func TestPythonSemantics(t *testing.T) {
	f, err := os.Open("testdata/cpython_py.jsonl")
	if err != nil {
		t.Fatal(err)
	}
	defer f.Close()
	sc := bufio.NewScanner(f)
	sc.Buffer(make([]byte, 1<<20), 1<<20)
	cells := 0
	for sc.Scan() {
		cell := loads(t, sc.Text()).(*pyvalue.Dict)
		op, _ := cell.Get("op")
		input, _ := cell.Get("input")
		extra, _ := cell.Get("extra")
		want, hasValue := cell.Get("value")
		exc, _ := cell.Get("exc")
		v := loads(t, input.(string))
		var got any
		var gotErr error
		switch op {
		case "iter":
			items, err := Iter(v)
			got, gotErr = items, err
			if items == nil && err == nil {
				got = []any{}
			}
		case "get":
			got, gotErr = Get(v, "k")
		case "int":
			got, gotErr = Int(v)
		case "contains":
			got = Contains(v.([]any), loads(t, extra.(string)))
		case "slice":
			n, _ := strconv.Atoi(extra.(string))
			got = Slice(v.(string), n)
		case "stror":
			got = StrOr(v)
		case "excrepr":
			_, err := Get(v, "k")
			got = err.(*Exc).Repr()
		default:
			t.Fatalf("op %v", op)
		}
		label := op.(string) + " " + input.(string)
		if hasValue {
			if gotErr != nil {
				t.Errorf("%s: raised %v, CPython %s", label, gotErr, pyvalue.JSONDumps(want))
				continue
			}
			if n, isBig := got.(*big.Int); isBig {
				got = n
			}
			if !pyvalue.Equal(got, want) {
				t.Errorf("%s: %s, CPython %s", label, pyvalue.JSONDumps(got), pyvalue.JSONDumps(want))
			}
		} else {
			pair := exc.([]any)
			e, isExc := gotErr.(*Exc)
			if !isExc || e.Type != pair[0] || e.Msg != pair[1] {
				t.Errorf("%s: %v, CPython %s: %s", label, gotErr, pair[0], pair[1])
			}
		}
		cells++
	}
	if cells < 50 {
		t.Fatalf("only %d cells", cells)
	}
}
