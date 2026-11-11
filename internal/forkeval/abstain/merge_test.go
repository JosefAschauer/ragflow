package abstain

import (
	"errors"
	"os"
	"testing"

	"ragflow/internal/forkeval/py"
	"ragflow/internal/pyvalue"
)

func loads(t *testing.T, text string) any {
	t.Helper()
	v, err := pyvalue.JSONLoads(text, 64, pyvalue.SurrogatePass)
	if err != nil {
		t.Fatalf("JSONLoads(%.80s): %v", text, err)
	}
	return v
}

func records(t *testing.T, text string) []*pyvalue.Dict {
	t.Helper()
	var out []*pyvalue.Dict
	for _, r := range loads(t, text).([]any) {
		out = append(out, r.(*pyvalue.Dict))
	}
	return out
}

// AE-2..AE-8b (WP9 U11b): MergeExport equals the §3.3 oracle over
// testdata/merge_goldens.json (vision_sidecar/harness/wp9_abstain_goldens.py
// merge, lab image): parity cells from the unmodified vendored
// merge_exported_candidates, the S5(a) cells from its body with only the
// retention line testing `scanned`; raise cells by type and message.
func TestMergeExportIsTheOracle(t *testing.T) {
	raw, err := os.ReadFile("testdata/merge_goldens.json")
	if err != nil {
		t.Fatal(err)
	}
	cellsV, _ := loads(t, string(raw)).(*pyvalue.Dict).Get("cells")
	cells := cellsV.([]any)
	if len(cells) < 19 {
		t.Fatalf("%d cells", len(cells))
	}
	for _, c := range cells {
		cell := c.(*pyvalue.Dict)
		get := func(k string) any { v, _ := cell.Get(k); return v }
		name := get("name").(string)
		scanned := map[string]bool{}
		for _, d := range get("scanned").([]any) {
			scanned[d.(string)] = true
		}
		out, err := MergeExport(records(t, get("prior").(string)), records(t, get("fresh").(string)), scanned)
		if want := get("error"); want != nil {
			pair := want.([]any)
			var exc *py.Exc
			if !errors.As(err, &exc) || exc.Type != pair[0] || exc.Msg != pair[1] {
				t.Errorf("%s: error %v, want %v", name, err, pair)
			}
			continue
		}
		if err != nil {
			t.Errorf("%s: %v", name, err)
			continue
		}
		list := make([]any, len(out))
		for i, r := range out {
			list[i] = r
		}
		if got, want := pyvalue.JSONDumps(list), pyvalue.JSONDumps(loads(t, get("result").(string))); got != want {
			t.Errorf("%s\n got %s\nwant %s", name, got, want)
		}
	}
}
