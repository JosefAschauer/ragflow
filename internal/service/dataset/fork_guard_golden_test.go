package dataset

import (
	"encoding/json"
	"os"
	"testing"

	"ragflow/internal/forkquery/route"
	"ragflow/internal/forksettings/validate"
)

// guardGoldenHelper is the settings golden's helper for update_dataset's
// embd_id block and the pagerank refusal after it (F-SET-4 v2 §6).
const guardGoldenHelper = "update_dataset embedding guard block"

type guardGoldenCase struct {
	Name  string `json:"name"`
	Input struct {
		Req json.RawMessage `json:"req"`
		KB  struct {
			EmbdID       string  `json:"embd_id"`
			TenantEmbdID *string `json:"tenant_embd_id"`
			ChunkNum     int64   `json:"chunk_num"`
		} `json:"kb"`
		Resolved string            `json:"resolved"`
		Check    []json.RawMessage `json:"check"`
		Env      map[string]string `json:"env"`
	} `json:"input"`
	Output struct {
		Return []json.RawMessage          `json:"return"`
		Req    map[string]json.RawMessage `json:"req"`
		Calls  []map[string]any           `json:"calls"`
	} `json:"output"`
}

// verdictOf is the check_embedding fixture as the worker would answer it.
func verdictOf(t *testing.T, check []json.RawMessage) *route.Verdict {
	t.Helper()
	switch string(check[0]) {
	case "true":
		return &route.Verdict{Status: "true", Data: check[1]}
	case `"not_effective"`:
		var ne struct {
			Code    int64           `json:"code"`
			Message string          `json:"message"`
			Data    json.RawMessage `json:"data"`
		}
		if err := json.Unmarshal(check[1], &ne); err != nil {
			t.Fatal(err)
		}
		return &route.Verdict{Status: "not_effective", Code: ne.Code, Message: ne.Message, Data: ne.Data}
	case "false":
		var message string
		if err := json.Unmarshal(check[1], &message); err != nil {
			t.Fatal(err)
		}
		return &route.Verdict{Status: "false", Message: message}
	}
	t.Fatalf("check fixture %s", check[0])
	return nil
}

// G4, G9 (settings golden): the fork's own update_dataset block, run by the
// generator with check_embedding as a fixture, answers each case as the fork
// PUT does here with the worker answering that fixture: the guard's text, no
// check without chunks or without a model change, the guard before the
// pagerank refusal (DOC_ENGINE infinity: the fixture engine refuses pagerank).
func TestForkGuardSettingsGolden(t *testing.T) {
	raw, err := os.ReadFile("../../../vision_sidecar/testdata/fork_settings_golden.json")
	if err != nil {
		t.Fatal(err)
	}
	var g struct {
		Helpers map[string]struct {
			Cases json.RawMessage `json:"cases"`
		} `json:"helpers"`
	}
	if err := json.Unmarshal(raw, &g); err != nil {
		t.Fatal(err)
	}
	var cases []guardGoldenCase
	if err := json.Unmarshal(g.Helpers[guardGoldenHelper].Cases, &cases); err != nil {
		t.Fatal(err)
	}
	if len(cases) < 7 {
		t.Fatalf("%d golden cases", len(cases))
	}
	for _, c := range cases {
		t.Run(c.Name, func(t *testing.T) {
			var req map[string]any
			if err := json.Unmarshal(c.Input.Req, &req); err != nil {
				t.Fatal(err)
			}
			// The world resolves the candidate to tm-1 and refuses pagerank
			// (qdrantTypedDocEngine), as the fork does under DOC_ENGINE infinity.
			if c.Input.Resolved != "tm-1" {
				t.Fatalf("resolve_model_id fixture %q is not this world's tm-1", c.Input.Resolved)
			}
			if _, ok := req["pagerank"]; ok && c.Input.Env["DOC_ENGINE"] != "infinity" {
				t.Fatal("a pagerank case outside DOC_ENGINE infinity is not this world")
			}
			svc, db, w, _ := checkWorld(t, c.Input.KB.ChunkNum)
			tenantEmbdID := ""
			if c.Input.KB.TenantEmbdID != nil {
				tenantEmbdID = *c.Input.KB.TenantEmbdID
			}
			setModel(t, db, c.Input.KB.EmbdID, tenantEmbdID)
			w.answer = &route.CheckAnswer{OK: true, Verdict: verdictOf(t, c.Input.Check)}
			useForkValidator(t, &fakeValidator{answers: []*validate.Answer{updateAnswer(string(c.Input.Req), `{}`)}})
			_, err := svc.UpdateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "kb-f", "tenant-1", nil, []byte(`{}`))

			checks := 0
			for _, call := range c.Output.Calls {
				if call["call"] == "check_embedding" {
					checks++
				}
			}
			if len(w.frames) != checks {
				t.Fatalf("%d checks, the fork ran %d", len(w.frames), checks)
			}
			if c.Output.Return == nil {
				if err != nil {
					t.Fatalf("the fork goes on; the PUT answered %v", err)
				}
				var embdID, resolved string
				_ = json.Unmarshal(c.Output.Req["embd_id"], &embdID)
				_ = json.Unmarshal(c.Output.Req["tenant_embd_id"], &resolved)
				assertModel(t, db, embdID, resolved)
				return
			}
			var message string
			if err := json.Unmarshal(c.Output.Return[1], &message); err != nil {
				t.Fatal(err)
			}
			if r := routeError(t, err); r.Message != message {
				t.Fatalf("answer %q, the fork %q", r.Message, message)
			}
			assertModel(t, db, c.Input.KB.EmbdID, tenantEmbdID)
		})
	}
}
