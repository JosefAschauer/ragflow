package dataset

import (
	"encoding/json"
	"os"
	"path/filepath"
	"testing"

	"ragflow/internal/forksettings/validate"
)

// The fork settings goldens are the web's request bodies (D24 slice A): the
// lab web's Jest tests assert that the fork settings form and the create
// dialog send exactly these bytes; these pins run the same files through the
// routes. The fork's request models are the validator's (the integration tier
// runs the real one); this tier pins the Go side: the bodies pass the route's
// own refusals and reach the validator untouched.
var forkSettingsGoldens = []string{"fork_settings_update_vision.json", "fork_settings_update_book.json", "fork_settings_create.json"}

func readForkSettingsGolden(t *testing.T, name string) []byte {
	t.Helper()
	body, err := os.ReadFile(filepath.Join("testdata", name))
	if err != nil {
		t.Fatal(err)
	}
	return body
}

// Each golden is in the fork's vocabulary: chunk_method, never parser_id or
// parse_type; no request-level ext; parser_config (when sent) holds no
// component-scoped key.
func TestForkSettingsGoldensAreTheForksRequestShape(t *testing.T) {
	for _, name := range forkSettingsGoldens {
		body := readForkSettingsGolden(t, name)
		var top map[string]json.RawMessage
		if err := json.Unmarshal(body, &top); err != nil {
			t.Fatalf("%s: %v", name, err)
		}
		for _, key := range []string{"parser_id", "parse_type", "ext"} {
			if _, ok := top[key]; ok {
				t.Errorf("%s sends %s", name, key)
			}
		}
		if _, ok := top["chunk_method"]; !ok {
			t.Errorf("%s sends no chunk_method", name)
		}
		if componentScopedSettings(body) {
			t.Errorf("%s sends component-scoped parser_config keys", name)
		}
	}
}

// The update goldens pass UpdateForkDataset's own refusals and reach the
// validator byte for byte, with the dataset id.
func TestForkSettingsUpdateGoldensReachTheValidator(t *testing.T) {
	for _, name := range []string{"fork_settings_update_vision.json", "fork_settings_update_book.json"} {
		t.Run(name, func(t *testing.T) {
			svc, _ := forkUpdateFixture(t, `{"chunk_token_num":512}`, 0)
			v := &fakeValidator{answers: []*validate.Answer{updateAnswer(`{"description":"golden"}`, `{}`)}}
			useForkValidator(t, v)
			contentType := "application/json"
			body := readForkSettingsGolden(t, name)
			if _, err := svc.UpdateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "kb-f", "tenant-1", &contentType, body); err != nil {
				t.Fatalf("UpdateForkDataset = %v", err)
			}
			if len(v.calls) != 1 || v.calls[0].Kind != validate.DatasetUpdate || string(v.calls[0].Body) != string(body) ||
				v.calls[0].DatasetID != "kb-f" {
				t.Fatalf("validator calls = %+v", v.calls)
			}
		})
	}
}

// The create golden reaches the validator byte for byte and creates a
// fork-profile dataset with the method it names.
func TestForkSettingsCreateGoldenReachesTheValidator(t *testing.T) {
	svc, db := forkCreateService(t)
	v := &fakeValidator{answers: []*validate.Answer{createAnswer(t, `{"name":"New manuals","parser_id":"book"}`, `{}`)}}
	useForkValidator(t, v)
	contentType := "application/json"
	body := readForkSettingsGolden(t, "fork_settings_create.json")
	result, err := svc.CreateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "tenant-1", &contentType, body)
	if err != nil {
		t.Fatalf("CreateForkDataset = %v", err)
	}
	if len(v.calls) != 1 || v.calls[0].Kind != validate.DatasetCreate || string(v.calls[0].Body) != string(body) {
		t.Fatalf("validator calls = %+v", v.calls)
	}
	if kb := kbRow(t, db, result["id"].(string)); kb.ParserID != "book" || result["chunk_method"] != "book" {
		t.Fatalf("created parser_id %q, chunk_method %v; want book", kb.ParserID, result["chunk_method"])
	}
}
