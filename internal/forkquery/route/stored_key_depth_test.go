package route

import (
	"errors"
	"strings"
	"testing"

	"ragflow/internal/entity"
)

// An api_key column nested past maxJSONDepth is a named refusal at the
// instance-row read (rebase prompt L30), not "keyed": the fork's
// _decode_api_key_config would catch json.loads' RecursionError and read the
// text as the key; the lab refuses what it cannot decode.
func TestStoredKeyRefusesNestingPastTheDepthBound(t *testing.T) {
	// The top-level container is depth 0: maxJSONDepth+1 nested lists are
	// the deepest text JSONLoads decodes.
	nest := func(n int) string { return strings.Repeat("[", n) + strings.Repeat("]", n) }
	deep := nest(maxJSONDepth + 2)
	keyed, err := storedKey(deep)
	var lab *labError
	if keyed || !errors.As(err, &lab) || lab.code != RefuseModelConfig {
		t.Errorf("storedKey(%d nested lists) = %v, %v; want a %s refusal", maxJSONDepth+2, keyed, err, RefuseModelConfig)
	}
	if keyed, err := storedKey(nest(maxJSONDepth + 1)); !keyed || err != nil {
		t.Fatalf("storedKey(%d nested lists) = %v, %v; want keyed (a non-object is the key)", maxJSONDepth+1, keyed, err)
	}

	nested := `{"api_key": ` + deep + `}`
	apiKey := func(row *entity.TenantModelInstance) *entity.TenantModelInstance {
		row.APIKey = nested
		return row
	}
	for _, tc := range []struct {
		name, golden string
		patch        patchStore
		refusal      string
	}{
		{"embedding instance api_key", "T1 text, one dataset", patchStore{instanceByID: apiKey, instanceByName: apiKey}, RefuseModelConfig},
		{"vision instance api_key", "V1 vision", patchStore{instanceByName: apiKey}, RefuseVisionModel},
	} {
		t.Run(tc.name, func(t *testing.T) {
			v := newT1(t, tc.golden)
			tc.patch.Store = v.shell.Store
			v.shell.Store = tc.patch
			wantAnswer(t, v.serve(t), 200, "102", labMessage(refused(tc.refusal)))
			if len(v.worker.frames) != 0 {
				t.Errorf("worker called")
			}
		})
	}
}
