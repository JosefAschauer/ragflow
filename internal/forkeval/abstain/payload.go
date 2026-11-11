package abstain

import (
	"fmt"
	"time"

	"ragflow/internal/pyvalue"
)

// PyIsoformatUTC is datetime.now(timezone.utc).isoformat() for t:
// YYYY-MM-DDTHH:MM:SS[.ffffff]+00:00, the fraction omitted when the
// microsecond is 0 (K22).
func PyIsoformatUTC(t time.Time) string {
	t = t.UTC()
	out := t.Format("2006-01-02T15:04:05")
	if micro := t.Nanosecond() / 1000; micro != 0 {
		out += fmt.Sprintf(".%06d", micro)
	}
	return out + "+00:00"
}

// ABPayload is save_ab_result's payload in its key order (Decision 13):
// dataset_id and model_id as given (model_id is str(model_id or "")), the
// UTC isoformat of computedAt, the sidecar's decisions and ab_result.
func ABPayload(datasetID, modelID string, computedAt time.Time, decisions, abResult any) *pyvalue.Dict {
	p := pyvalue.NewDict()
	p.Set("dataset_id", datasetID)
	p.Set("model_id", modelID)
	p.Set("computed_at", PyIsoformatUTC(computedAt))
	p.Set("decisions", decisions)
	p.Set("ab_result", abResult)
	return p
}
