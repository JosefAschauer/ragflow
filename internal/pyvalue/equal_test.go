package pyvalue

import (
	"bufio"
	"encoding/json"
	"os"
	"testing"
)

// TestEqualIsPythonEq pins Equal against CPython: each line of
// testdata/cpython_equal.jsonl is [a, b, json.loads(a) == json.loads(b)] as
// CPython printed it (wp9_mutation.md U2 records the command). Equal is
// symmetric, so every cell is checked both ways.
func TestEqualIsPythonEq(t *testing.T) {
	f, err := os.Open("testdata/cpython_equal.jsonl")
	if err != nil {
		t.Fatal(err)
	}
	defer f.Close()
	sc := bufio.NewScanner(f)
	sc.Buffer(make([]byte, 1<<20), 1<<20)
	cells := 0
	for sc.Scan() {
		var cell [3]any
		if err := json.Unmarshal(sc.Bytes(), &cell); err != nil {
			t.Fatalf("cell %q: %v", sc.Text(), err)
		}
		a, b, want := cell[0].(string), cell[1].(string), cell[2].(bool)
		va, err := JSONLoads(a, 32, SurrogatePass)
		if err != nil {
			t.Fatalf("JSONLoads(%s): %v", a, err)
		}
		vb, err := JSONLoads(b, 32, SurrogatePass)
		if err != nil {
			t.Fatalf("JSONLoads(%s): %v", b, err)
		}
		if got := Equal(va, vb); got != want {
			t.Errorf("Equal(%s, %s) = %v, CPython %v", a, b, got, want)
		}
		if got := Equal(vb, va); got != want {
			t.Errorf("Equal(%s, %s) = %v, CPython %v", b, a, got, want)
		}
		cells++
	}
	if err := sc.Err(); err != nil {
		t.Fatal(err)
	}
	if cells < 50 {
		t.Fatalf("only %d cells read", cells)
	}
}
