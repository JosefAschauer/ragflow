package visioncanonical

import (
	"bytes"
	"encoding/json"
	"os"
	"testing"
)

// sourceNameCases is the case list the sidecar's check_source_name test reads
// too (vision_sidecar/test_canonical.py, P19).
const sourceNameCases = "../../vision_sidecar/testdata/source_name_cases.json"

func readSourceNameCases(t *testing.T) (admit, refuse []string) {
	t.Helper()
	data, err := os.ReadFile(sourceNameCases)
	if err != nil {
		t.Fatal(err)
	}
	var cases struct {
		Admit  []string `json:"admit"`
		Refuse []string `json:"refuse"`
	}
	if err := json.Unmarshal(data, &cases); err != nil {
		t.Fatal(err)
	}
	if len(cases.Admit) == 0 || len(cases.Refuse) == 0 {
		t.Fatal("empty source-name cases")
	}
	return cases.Admit, cases.Refuse
}

func TestSourceNameMatchesSidecarCases(t *testing.T) {
	admit, refuse := readSourceNameCases(t)
	for _, name := range admit {
		if !sourceName(name) {
			t.Errorf("refused %q, the sidecar admits it", name)
		}
	}
	for _, name := range refuse {
		if sourceName(name) {
			t.Errorf("admitted %q, the sidecar refuses it", name)
		}
	}
}

// A request whose source and task carry a name with folder segments (a
// WebDAV path) is valid end to end; the plan, index and enrich calls of such
// a document fail at this check otherwise.
func TestRequestAdmitsFolderSegmentName(t *testing.T) {
	admit, _ := readSourceNameCases(t)
	for _, name := range admit {
		encoded, err := json.Marshal(name)
		if err != nil {
			t.Fatal(err)
		}
		data := mutateRequest(t, func(r *Request) {
			r.Source.Name = name
			r.Task = bytes.Replace(r.Task, []byte(`"source.pdf"`), encoded, 1)
		})
		if _, err := ValidateRequest(data, testExpected(), testLimits()); err != nil {
			t.Errorf("%q: %v", name, err)
		}
	}
}
