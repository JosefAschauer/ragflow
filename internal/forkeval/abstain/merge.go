// Package abstain is the lab's port of the fork's abstain-candidate export and
// A/B scripts (wp9_u11_design.md): the merge of prior and fresh records with
// the S5(a) fix, the S4/S5 writes and the two command flows.
package abstain

import (
	"math"

	"ragflow/internal/forkeval/py"
	"ragflow/internal/pyvalue"
)

// MergeExport is artifact_gold_service.merge_exported_candidates with the
// S5(a) fix (§3.3): a prior record is kept only when its canonical is falsy
// or its canonical.doc_id is not a scanned document (scanned: every document
// whose discovery ran to completion, with or without candidates); every fresh
// record is appended, carrying a prior human label when the prior record of
// the same candidate_key (the last one, over the whole prior) has a label and
// an equal canonical (Python ==, pyvalue.Equal). The fork's raise cases are
// errors (*py.Exc), in the fork's order: a prior record without candidate_key
// (KeyError) or with an unhashable one (TypeError); a fresh record's truthy
// canonical without doc_id (KeyError), not subscriptable by a str (TypeError)
// or with an unhashable doc_id (TypeError); a prior truthy canonical that is
// not a dict (AttributeError) or an unhashable prior doc_id; a fresh record
// without candidate_key.
func MergeExport(prior, fresh []*pyvalue.Dict, scanned map[string]bool) ([]*pyvalue.Dict, error) {
	type entry struct {
		key    any
		record *pyvalue.Dict
	}
	// prior_by_key = {r["candidate_key"]: r for r in prior_records}: the first
	// key object stays, the last record wins.
	var byKey []entry
	for _, r := range prior {
		key, err := candidateKey(r)
		if err != nil {
			return nil, err
		}
		found := false
		for i := range byKey {
			if keyEqual(byKey[i].key, key) {
				byKey[i].record, found = r, true
				break
			}
		}
		if !found {
			byKey = append(byKey, entry{key, r})
		}
	}
	// refreshed_docs = {r["canonical"]["doc_id"] for r in fresh_records if
	// r.get("canonical")}: evaluated for its raises only (gold:208); retention
	// tests scanned (S5(a)).
	for _, f := range fresh {
		canonical, _ := f.Get("canonical")
		if !pyvalue.Truthy(canonical) {
			continue
		}
		docID, err := getItem(canonical, "doc_id")
		if err != nil {
			return nil, err
		}
		if err := hashable(docID); err != nil {
			return nil, err
		}
	}
	out := []*pyvalue.Dict{}
	for _, r := range prior {
		canonical, _ := r.Get("canonical")
		if !pyvalue.Truthy(canonical) {
			out = append(out, r)
			continue
		}
		docID, err := py.Get(canonical, "doc_id")
		if err != nil {
			return nil, err
		}
		if err := hashable(docID); err != nil {
			return nil, err
		}
		if s, isText := docID.(string); !isText || !scanned[s] {
			out = append(out, r)
		}
	}
	for _, f := range fresh {
		key, err := candidateKey(f)
		if err != nil {
			return nil, err
		}
		var old *pyvalue.Dict
		for _, e := range byKey {
			if keyEqual(e.key, key) {
				old = e.record
				break
			}
		}
		if old != nil {
			label, _ := old.Get("label")
			oldCanonical, _ := old.Get("canonical")
			freshCanonical, _ := f.Get("canonical")
			if label != nil && pyvalue.Equal(oldCanonical, freshCanonical) {
				carried := pyvalue.NewDict()
				for _, k := range f.Keys() {
					v, _ := f.Get(k)
					carried.Set(k, v)
				}
				for _, k := range []string{"label", "labeler", "labeled_at"} {
					v, _ := old.Get(k)
					carried.Set(k, v)
				}
				f = carried
			}
		}
		out = append(out, f)
	}
	return out, nil
}

func candidateKey(r *pyvalue.Dict) (any, error) {
	key, ok := r.Get("candidate_key")
	if !ok {
		return nil, &py.Exc{Type: "KeyError", Msg: "'candidate_key'"}
	}
	return key, hashable(key)
}

// getItem is value[key] for a str key: a dict's value (KeyError when absent);
// a str or list raises TypeError on a str index, any other value is not
// subscriptable.
func getItem(value any, key string) (any, error) {
	switch x := value.(type) {
	case *pyvalue.Dict:
		if v, ok := x.Get(key); ok {
			return v, nil
		}
		return nil, &py.Exc{Type: "KeyError", Msg: pyvalue.StrRepr(key)}
	case string:
		return nil, &py.Exc{Type: "TypeError", Msg: "string indices must be integers, not 'str'"}
	case []any:
		return nil, &py.Exc{Type: "TypeError", Msg: "list indices must be integers or slices, not str"}
	}
	return nil, &py.Exc{Type: "TypeError", Msg: "'" + py.TypeName(value) + "' object is not subscriptable"}
}

// hashable refuses the JSON values Python cannot hash.
func hashable(v any) error {
	switch v.(type) {
	case []any, *pyvalue.Dict:
		return &py.Exc{Type: "TypeError", Msg: "unhashable type: '" + py.TypeName(v) + "'"}
	}
	return nil
}

// keyEqual is a dict lookup's match: identity (every json NaN is one object),
// then ==.
func keyEqual(a, b any) bool {
	fa, aFloat := a.(float64)
	fb, bFloat := b.(float64)
	if aFloat && bFloat && math.IsNaN(fa) && math.IsNaN(fb) {
		return true
	}
	return pyvalue.Equal(a, b)
}
