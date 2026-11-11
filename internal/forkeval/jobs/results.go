package jobs

import (
	"math"
	"math/big"
	"sort"
	"strconv"
	"strings"

	"ragflow/internal/pyvalue"
)

// coverageRow is one concept's probe outcome (coverage_api._probe_concept,
// plus failed_queries, §3.6).
type coverageRow struct {
	concept    string
	firstQuery string
	bestRank   int64
	matched    string
	bestQuery  string
	branch     string
	branches   map[string]bool
	failed     int
}

func (r *coverageRow) dict() *pyvalue.Dict {
	d := pyvalue.NewDict()
	d.Set("concept", r.concept)
	query := r.bestQuery
	if query == "" {
		query = r.firstQuery
	}
	d.Set("query", query)
	d.Set("best_rank", big.NewInt(r.bestRank))
	d.Set("matched", r.matched)
	d.Set("branch", r.branch)
	branches := make([]string, 0, len(r.branches))
	for b := range r.branches {
		branches = append(branches, b)
	}
	sort.Strings(branches)
	list := make([]any, len(branches))
	for i, b := range branches {
		list[i] = b
	}
	d.Set("branches", list)
	d.Set("failed_queries", big.NewInt(int64(r.failed)))
	return d
}

// coverageResult is _run_coverage_job's result with RC-a's unprobed bucket
// (D3): covered when a successful query grounded at rank ≤ coveredRank;
// otherwise unprobed when a query failed (its best successful rank kept);
// absent when every query succeeded with no grounding; weak otherwise. The
// buckets are sorted as the fork's (absent and unprobed by concept, weak by
// -best_rank, covered by best_rank; stable).
func coverageResult(rows []*coverageRow, gaps map[string][]string, failedTotal int, coveredRank int64) *pyvalue.Dict {
	buckets := map[string][]*coverageRow{}
	for _, r := range rows {
		var name string
		switch {
		case r.bestRank > 0 && r.bestRank <= coveredRank:
			name = "covered"
		case r.failed > 0:
			name = "unprobed"
		case r.bestRank == 0:
			name = "absent"
		default:
			name = "weak"
		}
		buckets[name] = append(buckets[name], r)
	}
	sort.SliceStable(buckets["absent"], func(a, b int) bool { return buckets["absent"][a].concept < buckets["absent"][b].concept })
	sort.SliceStable(buckets["unprobed"], func(a, b int) bool { return buckets["unprobed"][a].concept < buckets["unprobed"][b].concept })
	sort.SliceStable(buckets["weak"], func(a, b int) bool { return buckets["weak"][a].bestRank > buckets["weak"][b].bestRank })
	sort.SliceStable(buckets["covered"], func(a, b int) bool { return buckets["covered"][a].bestRank < buckets["covered"][b].bestRank })
	order := []string{"absent", "weak", "covered", "unprobed"}
	summary := pyvalue.NewDict()
	bucketDict := pyvalue.NewDict()
	for _, name := range order {
		summary.Set(name, big.NewInt(int64(len(buckets[name]))))
		list := make([]any, len(buckets[name]))
		for i, r := range buckets[name] {
			list[i] = r.dict()
		}
		bucketDict.Set(name, list)
	}
	branchCount := map[string]int64{}
	for _, r := range rows {
		if r.bestRank > 0 {
			branchCount[r.branch]++
		}
	}
	branchNames := make([]string, 0, len(branchCount))
	for b := range branchCount {
		branchNames = append(branchNames, b)
	}
	sort.Strings(branchNames)
	branchSummary := pyvalue.NewDict()
	for _, b := range branchNames {
		branchSummary.Set(b, big.NewInt(branchCount[b]))
	}
	surfaces := make([]string, 0, len(gaps))
	for s := range gaps {
		surfaces = append(surfaces, s)
	}
	sort.Strings(surfaces)
	gapDict := pyvalue.NewDict()
	for _, s := range surfaces {
		owners := make([]any, len(gaps[s]))
		for i, o := range gaps[s] {
			owners[i] = o
		}
		gapDict.Set(s, owners)
	}
	out := pyvalue.NewDict()
	out.Set("summary", summary)
	out.Set("branch_summary", branchSummary)
	out.Set("buckets", bucketDict)
	out.Set("total", big.NewInt(int64(len(rows))))
	out.Set("vocabulary_gaps", gapDict)
	out.Set("failed_queries", big.NewInt(int64(failedTotal)))
	return out
}

// errorRow is the evaluation runner's row of a case it could not score.
func errorRow(question, message string) *pyvalue.Dict {
	row := pyvalue.NewDict()
	row.Set("question", question)
	row.Set("error", message)
	return row
}

// The evaluation runner's notes (evaluation_api._run_retrieval_eval).
const noPositivesNote = "No gold cases with positive citations yet."

func skippedNote(skipped int) string {
	return "Skipped " + strconv.Itoa(skipped) + " multi-turn gold case(s) without an explicit question; " +
		"retrieval mode cannot evaluate them without conversation context."
}

// emptyEvalResult is the runner's result without a case to run.
func emptyEvalResult(skipped int) *pyvalue.Dict {
	summary := pyvalue.NewDict()
	summary.Set("n", big.NewInt(0))
	out := pyvalue.NewDict()
	out.Set("summary", summary)
	out.Set("cases", []any{})
	note := noPositivesNote
	if skipped > 0 {
		note = skippedNote(skipped)
	}
	out.Set("note", note)
	return out
}

// evalResult is the runner's result over its rows (in case order): n, the
// means of the numeric values rounded as round(x, 3), the count of rows with
// false positives, the rows sorted by recall ascending with a missing recall
// as 1 (stable: ties keep case order, D9), and the multi-turn note.
func evalResult(rows []*pyvalue.Dict, skipped int) *pyvalue.Dict {
	summary := pyvalue.NewDict()
	summary.Set("n", big.NewInt(int64(len(rows))))
	for _, f := range []struct{ name, key string }{{"mean_recall", "recall"}, {"mean_page_recall", "page_recall"},
		{"mean_doc_recall", "doc_recall"}, {"mean_mrr", "mrr"}} {
		var values []any
		for _, r := range rows {
			if v, ok := numeric(r, f.key); ok {
				values = append(values, v)
			}
		}
		if len(values) == 0 {
			summary.Set(f.name, nil)
		} else {
			summary.Set(f.name, Round3(pyMean(values)))
		}
	}
	withFP := int64(0)
	for _, r := range rows {
		if fp, _ := r.Get("false_positives"); pyvalue.Truthy(fp) {
			withFP++
		}
	}
	summary.Set("cases_with_false_positive", big.NewInt(withFP))
	sorted := append([]*pyvalue.Dict(nil), rows...)
	sort.SliceStable(sorted, func(a, b int) bool { return recallKey(sorted[a]) < recallKey(sorted[b]) })
	cases := make([]any, len(sorted))
	for i, r := range sorted {
		cases[i] = r
	}
	out := pyvalue.NewDict()
	out.Set("summary", summary)
	out.Set("cases", cases)
	if skipped > 0 {
		out.Set("note", skippedNote(skipped))
	}
	return out
}

// numeric is r.get(key) when isinstance(r.get(key), (int, float)): a
// *big.Int, a bool or a float64.
func numeric(r *pyvalue.Dict, key string) (any, bool) {
	v, _ := r.Get(key)
	switch v.(type) {
	case float64, *big.Int, bool:
		return v, true
	}
	return nil, false
}

// pyMean is sum(values) / len(values) as CPython 3.13 computes it over ints,
// bools and floats: the leading ints summed exactly (an all-int sum divides
// exactly, correctly rounded), the first float added to that int, the rest
// added with Neumaier compensation (bltinmodule.c cs_add), the compensation
// added at the end when it is non-zero and finite, then a true division by
// the count. An int past the float range is infinity here (CPython raises
// OverflowError).
func pyMean(values []any) float64 {
	exact := new(big.Int)
	i := 0
	for ; i < len(values); i++ {
		if n, isInt := pyInt(values[i]); isInt {
			exact.Add(exact, n)
			continue
		}
		break
	}
	count := big.NewInt(int64(len(values)))
	if i == len(values) {
		mean, _ := new(big.Rat).SetFrac(exact, count).Float64()
		return mean
	}
	start, _ := new(big.Float).SetInt(exact).Float64()
	hi, lo := start+values[i].(float64), 0.0
	for _, v := range values[i+1:] {
		x, isFloat := v.(float64)
		if !isFloat {
			n, _ := pyInt(v)
			x, _ = new(big.Float).SetInt(n).Float64()
		}
		t := hi + x
		if math.Abs(hi) >= math.Abs(x) {
			lo += (hi - t) + x
		} else {
			lo += (x - t) + hi
		}
		hi = t
	}
	if lo != 0 && !math.IsInf(lo, 0) && !math.IsNaN(lo) {
		hi += lo
	}
	return hi / float64(len(values))
}

// pyInt is an int or bool value as an integer.
func pyInt(v any) (*big.Int, bool) {
	switch x := v.(type) {
	case *big.Int:
		return x, true
	case bool:
		if x {
			return big.NewInt(1), true
		}
		return new(big.Int), true
	}
	return nil, false
}

// number is isinstance(r.get(key), (int, float)) and its value.
func number(r *pyvalue.Dict, key string) (float64, bool) {
	v, _ := r.Get(key)
	switch x := v.(type) {
	case float64:
		return x, true
	case *big.Int:
		f, _ := new(big.Float).SetInt(x).Float64()
		return f, true
	case bool:
		if x {
			return 1, true
		}
		return 0, true
	}
	return 0, false
}

// recallKey is the runner's sort key: recall, or 1 when it is None.
func recallKey(r *pyvalue.Dict) float64 {
	if v, _ := r.Get("recall"); v != nil {
		if f, ok := number(r, "recall"); ok {
			return f
		}
	}
	return 1
}

// Round3 is Python's round(x, 3): the exact binary value rounded half to even
// at the third decimal.
func Round3(x float64) float64 {
	exact := new(big.Float).SetFloat64(x).Text('f', 1100)
	neg := strings.HasPrefix(exact, "-")
	exact = strings.TrimPrefix(exact, "-")
	intPart, frac, _ := strings.Cut(exact, ".")
	frac += "0000"
	keep, rest := frac[:3], frac[3:]
	digits := []byte(intPart + keep)
	up := false
	switch {
	case rest[0] > '5':
		up = true
	case rest[0] == '5':
		up = strings.TrimRight(rest[1:], "0") != "" || (digits[len(digits)-1]-'0')%2 == 1
	}
	if up {
		i := len(digits) - 1
		for ; i >= 0 && digits[i] == '9'; i-- {
			digits[i] = '0'
		}
		if i < 0 {
			digits = append([]byte{'1'}, digits...)
		} else {
			digits[i]++
		}
	}
	s := string(digits[:len(digits)-3]) + "." + string(digits[len(digits)-3:])
	if neg {
		s = "-" + s
	}
	f, _ := strconv.ParseFloat(s, 64)
	return f
}
