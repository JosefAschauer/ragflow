package forkrun

import (
	"sort"
	"sync"

	"go.uber.org/zap"

	"ragflow/internal/common"
)

// costRecord is the admission's process-local memory of what a sidecar child
// of each kind cost (p5_u2_fewer_workers_design.md v3.2, 3.2): per kind the
// completed observations (n, tree peak) as two dominance-pruned staircases,
// the largest completed n, the refusal observations, and the counts the
// measurement reads. Empty at every ingestor start; never seeded.
type costRecord struct {
	mu    sync.Mutex
	kinds map[string]*kindRecord
}

// kindRecord is one kind's record. upper keeps an observation only if its
// peak exceeds every observation at a smaller n (upper(n) = the largest peak
// seen at a request no larger than n); lower keeps one only if its peak is
// below every observation at a larger n (lower(n) = the smallest peak seen
// at a request no smaller than n). Both are sorted by n. peaks holds the
// largest completed peak at each exact n (R4's evidence reading); refusals
// the sizes a kill while the child was the cgroup refused.
type kindRecord struct {
	upper, lower []costStep
	peaks        map[int64]int64
	refusals     map[int64]costRefusal
	nMax         int64
	// completed is how many observations were entered, underruns how many
	// warm children peaked above their estimate.
	completed, underruns int
}

type costStep struct{ n, peak int64 }

// costRefusal is a refusal observation: the kill-time figures of a child
// that was the cgroup when the kernel killed it.
type costRefusal struct{ peak, used, tree, floor int64 }

func newCostRecord() *costRecord { return &costRecord{kinds: map[string]*kindRecord{}} }

func (r *costRecord) kind(kind string) *kindRecord {
	k := r.kinds[kind]
	if k == nil {
		k = &kindRecord{peaks: map[int64]int64{}, refusals: map[int64]costRefusal{}}
		r.kinds[kind] = k
	}
	return k
}

// estimate is rule R3: no observation or n above the largest completed n is
// cold (no estimate, never an extrapolation); otherwise max(upper(n),
// lower(n)).
func (r *costRecord) estimate(kind string, n int64) (est int64, warm bool) {
	r.mu.Lock()
	defer r.mu.Unlock()
	k := r.kinds[kind]
	if k == nil || k.completed == 0 || n > k.nMax {
		return 0, false
	}
	return max(k.upperAt(n), k.lowerAt(n)), true
}

// upperAt is the largest peak of the upper staircase at a step no larger
// than n (0 when none).
func (k *kindRecord) upperAt(n int64) int64 {
	var peak int64
	for _, s := range k.upper {
		if s.n > n {
			break
		}
		peak = s.peak
	}
	return peak
}

// lowerAt is the peak of the lower staircase's first step at or above n (0
// when none).
func (k *kindRecord) lowerAt(n int64) int64 {
	for _, s := range k.lower {
		if s.n >= n {
			return s.peak
		}
	}
	return 0
}

// observe enters a completed child's tree peak at n; est is what the child
// was admitted with (0 for a cold child), counted as an underrun when the
// peak exceeded it.
func (r *costRecord) observe(kind string, n, peak, est int64) {
	r.mu.Lock()
	defer r.mu.Unlock()
	k := r.kind(kind)
	k.completed++
	if est > 0 && peak > est {
		k.underruns++
	}
	if peak > k.peaks[n] {
		k.peaks[n] = peak
	}
	k.nMax = max(k.nMax, n)
	// upper: a step only above every peak at a smaller or equal n; later
	// steps it dominates (no larger peak) go.
	if peak > k.upperAt(n) {
		kept := k.upper[:0:0]
		for _, s := range k.upper {
			if s.n < n || s.peak > peak {
				kept = append(kept, s)
			}
		}
		k.upper = insertStep(kept, costStep{n, peak})
	}
	// lower: a step only below every peak at a larger or equal n; earlier
	// steps it dominates (no smaller peak) go.
	if below := k.lowerAbove(n); below == 0 || peak < below {
		kept := k.lower[:0:0]
		for _, s := range k.lower {
			if s.n > n || s.peak < peak {
				kept = append(kept, s)
			}
		}
		k.lower = insertStep(kept, costStep{n, peak})
	}
}

// lowerAbove is the smallest peak of the lower staircase at a step at or
// above n (0 when none): the bound a new step at n must be below.
func (k *kindRecord) lowerAbove(n int64) int64 {
	var peak int64
	for _, s := range k.lower {
		if s.n >= n && (peak == 0 || s.peak < peak) {
			peak = s.peak
		}
	}
	return peak
}

func insertStep(steps []costStep, step costStep) []costStep {
	i := sort.Search(len(steps), func(i int) bool { return steps[i].n >= step.n })
	steps = append(steps, costStep{})
	copy(steps[i+1:], steps[i:])
	steps[i] = step
	return steps
}

// killed rolls the record back after the kernel killed a child at n (R2-4):
// every retained step and every exact-n peak at n >= n_killed goes, n_max
// becomes the largest retained step below (none: cold everywhere). With
// refuse, the kill becomes a refusal observation at exactly n (R2-3: the
// child was the cgroup, U - tree <= floor at the last sample).
func (r *costRecord) killed(kind string, n int64, refuse bool, refusal costRefusal) {
	r.mu.Lock()
	defer r.mu.Unlock()
	k := r.kind(kind)
	keep := func(steps []costStep) []costStep {
		kept := steps[:0:0]
		for _, s := range steps {
			if s.n < n {
				kept = append(kept, s)
			}
		}
		return kept
	}
	k.upper, k.lower = keep(k.upper), keep(k.lower)
	for size := range k.peaks {
		if size >= n {
			delete(k.peaks, size)
		}
	}
	k.nMax = 0
	for _, s := range append(append([]costStep{}, k.upper...), k.lower...) {
		k.nMax = max(k.nMax, s.n)
	}
	if refuse {
		k.refusals[n] = refusal
	}
	common.Warn("fork admission: child killed; record rolled back", zap.String("kind", kind), zap.Int64("n", n),
		zap.Bool("refusal", refuse), zap.Int64("n_max", k.nMax), zap.Int64("used", refusal.used), zap.Int64("tree", refusal.tree),
		zap.Int64("floor", refusal.floor))
}

// evidence is R4's evidence reading at exactly n: a refusal observation, or
// a completed observation whose own tree peak no longer fits alone with
// today's parent + tmp + floor against limit. It returns the peak that refuses
// and true; an estimate that fails R4 is not evidence (the child runs cold).
func (r *costRecord) evidence(kind string, n, parent, tmp, floor, limit int64) (peak int64, refused bool) {
	r.mu.Lock()
	defer r.mu.Unlock()
	k := r.kinds[kind]
	if k == nil {
		return 0, false
	}
	if refusal, ok := k.refusals[n]; ok {
		return refusal.peak, true
	}
	if peak, ok := k.peaks[n]; ok && peak+parent+tmp+floor > limit {
		return peak, true
	}
	return 0, false
}

// refused is the refusal observation at exactly n, if any: evidence that
// needs no reading.
func (r *costRecord) refused(kind string, n int64) (peak int64, refused bool) {
	r.mu.Lock()
	defer r.mu.Unlock()
	if k := r.kinds[kind]; k != nil {
		if refusal, ok := k.refusals[n]; ok {
			return refusal.peak, true
		}
	}
	return 0, false
}

// dump is the record's state for the admission's record line (section 8).
func (r *costRecord) dump() []zap.Field {
	r.mu.Lock()
	defer r.mu.Unlock()
	fields := make([]zap.Field, 0, len(r.kinds))
	for kind, k := range r.kinds {
		fields = append(fields, zap.Any(kind, map[string]any{"n_max": k.nMax, "upper": steps(k.upper), "lower": steps(k.lower),
			"refusals": len(k.refusals), "completed": k.completed, "underruns": k.underruns}))
	}
	return fields
}

func steps(s []costStep) [][2]int64 {
	out := make([][2]int64, len(s))
	for i, step := range s {
		out[i] = [2]int64{step.n, step.peak}
	}
	return out
}
