package forkrun

import (
	"reflect"
	"testing"
)

// Pins of the cost record (p5_u2_fewer_workers_design.md v3.2, 3.2 and the
// section 7 cells "record", "staircases", "R4, evidence reading", "OOM
// underrun", "rollback on the pruned record").

const mib = 1 << 20

// record cell: no observation is cold; n <= n_max is max(upper, lower); n >
// n_max is cold (never an extrapolation); a smaller n after a larger
// observation is warm (the F4 order).
func TestCostRecordEstimateIsColdBeyondTheLargestObservation(t *testing.T) {
	r := newCostRecord()
	if _, warm := r.estimate("canonical", 10*mib); warm {
		t.Fatal("an empty record estimated")
	}
	r.observe("canonical", 100*mib, 4*mib, 0)
	if est, warm := r.estimate("canonical", 100*mib); !warm || est != 4*mib {
		t.Fatalf("est(100) = %d, %v; want 4 MiB warm", est, warm)
	}
	if est, warm := r.estimate("canonical", 10*mib); !warm || est != 4*mib {
		t.Fatalf("est(10) = %d, %v; want warm at the larger observation's peak", est, warm)
	}
	if _, warm := r.estimate("canonical", 101*mib); warm {
		t.Fatal("est beyond n_max was warm: an extrapolation")
	}
	if _, warm := r.estimate("index", 10*mib); warm {
		t.Fatal("another kind read the canonical observation")
	}
}

// staircases cell (r3 F5): observations (37, 4.1), (97, 4.1), (270, 6.5)
// give est(37) = est(97) = 4.1, est(150) = 6.5, est(300) cold; a later
// (50, 6.0) raises est(50..97) to 6.0 and leaves est(37) at 4.1; the pruned
// record holds only the steps. Peaks are in tenths of a GiB, n in MiB.
func TestCostRecordStaircases(t *testing.T) {
	r := newCostRecord()
	for _, o := range [][2]int64{{37, 41}, {97, 41}, {270, 65}} {
		r.observe("canonical", o[0]*mib, o[1], 0)
	}
	est := func(n int64) int64 {
		t.Helper()
		got, warm := r.estimate("canonical", n*mib)
		if !warm {
			t.Fatalf("est(%d) cold", n)
		}
		return got
	}
	if est(37) != 41 || est(97) != 41 || est(150) != 65 {
		t.Fatalf("est(37, 97, 150) = %d, %d, %d; want 4.1, 4.1, 6.5", est(37), est(97), est(150))
	}
	if _, warm := r.estimate("canonical", 300*mib); warm {
		t.Fatal("est(300) warm")
	}
	k := r.kinds["canonical"]
	if want := []costStep{{37 * mib, 41}, {270 * mib, 65}}; !reflect.DeepEqual(k.upper, want) {
		t.Fatalf("upper = %v; want %v", k.upper, want)
	}
	if want := []costStep{{97 * mib, 41}, {270 * mib, 65}}; !reflect.DeepEqual(k.lower, want) {
		t.Fatalf("lower = %v; want %v", k.lower, want)
	}
	r.observe("canonical", 50*mib, 60, 0)
	if est(50) != 60 || est(97) != 60 || est(37) != 41 || est(150) != 65 {
		t.Fatalf("after (50, 6.0): est(50, 97, 37, 150) = %d, %d, %d, %d; want 6.0, 6.0, 4.1, 6.5", est(50), est(97), est(37), est(150))
	}
	if want := []costStep{{37 * mib, 41}, {50 * mib, 60}, {270 * mib, 65}}; !reflect.DeepEqual(k.upper, want) {
		t.Fatalf("upper = %v; want %v", k.upper, want)
	}
	if want := []costStep{{97 * mib, 41}, {270 * mib, 65}}; !reflect.DeepEqual(k.lower, want) {
		t.Fatalf("lower = %v; want the (50, 6.0) observation pruned: %v", k.lower, want)
	}
}

// R4 evidence cell (r3 F6, R2-2): a refusal observation at n, or a completed
// observation at n whose own peak no longer fits with today's parent + tmp +
// floor, refuses; a refusal at n' != n refuses nothing at n; an estimate that
// fails is no evidence.
func TestCostRecordEvidenceRefusesAtTheExactSizeOnly(t *testing.T) {
	r := newCostRecord()
	const limit = 20 * mib
	r.observe("index", 100*mib, 12*mib, 0)
	if _, refused := r.evidence("index", 100*mib, 2*mib, 0, 4*mib, limit); refused {
		t.Fatal("a completed observation that fits refused")
	}
	if peak, refused := r.evidence("index", 100*mib, 2*mib, 0, 7*mib, limit); !refused || peak != 12*mib {
		t.Fatalf("peak %d, refused %v; want the completed observation at this n, 12 + 2 + 7 > 20", peak, refused)
	}
	// est(90) = 12 MiB fails R4 with a 7 MiB floor, but there is no completed
	// observation at exactly 90 MiB: no evidence (the child runs cold).
	if est, warm := r.estimate("index", 90*mib); !warm || est != 12*mib {
		t.Fatalf("est(90) = %d, %v", est, warm)
	}
	if _, refused := r.evidence("index", 90*mib, 2*mib, 0, 7*mib, limit); refused {
		t.Fatal("refused on the estimate")
	}
	r.killed("index", 150*mib, true, costRefusal{peak: 19 * mib})
	if peak, refused := r.evidence("index", 150*mib, 0, 0, 0, limit); !refused || peak != 19*mib {
		t.Fatalf("peak %d, refused %v; want the refusal observation", peak, refused)
	}
	for _, n := range []int64{149 * mib, 151 * mib, 200 * mib} {
		if _, refused := r.evidence("index", n, 0, 0, 0, limit); refused {
			t.Fatalf("a refusal at 150 MiB refused %d", n/mib)
		}
	}
}

// OOM underrun cell (r3 F7, R2-3, R2-4): a killed child drops the retained
// steps at n >= n_killed and n_max falls to the largest step below; it is a
// refusal observation only when the caller found the child was the cgroup;
// a completed underrun updates the staircases and is counted.
func TestCostRecordKillRollsBackAndRefusesOnlyWhenAlone(t *testing.T) {
	r := newCostRecord()
	r.observe("canonical", 100*mib, 4*mib, 0)
	r.observe("canonical", 200*mib, 6*mib, 0)
	r.observe("canonical", 300*mib, 8*mib, 0)
	// Under contention: cold again, no refusal.
	r.killed("canonical", 200*mib, false, costRefusal{})
	k := r.kinds["canonical"]
	if k.nMax != 100*mib || len(k.refusals) != 0 || len(k.peaks) != 1 {
		t.Fatalf("after the kill: n_max %d, refusals %d, peaks %v; want 100 MiB, none, {100}", k.nMax/mib, len(k.refusals), k.peaks)
	}
	if _, warm := r.estimate("canonical", 200*mib); warm {
		t.Fatal("the killed size is still warm")
	}
	if est, warm := r.estimate("canonical", 100*mib); !warm || est != 4*mib {
		t.Fatalf("est(100) = %d, %v; want the retained step", est, warm)
	}
	// The kill peak is never a warm estimate: a later child at 250 MiB is cold.
	if _, warm := r.estimate("canonical", 250*mib); warm {
		t.Fatal("a size above the rolled-back record is warm")
	}
	// Alone (U - tree <= floor): a refusal at n_killed only.
	r.killed("canonical", 300*mib, true, costRefusal{peak: 20 * mib, used: 21 * mib, tree: 20 * mib, floor: 1 * mib})
	if _, refused := r.evidence("canonical", 300*mib, 0, 0, 0, 1<<40); !refused {
		t.Fatal("no refusal observation at the killed size")
	}
	if _, refused := r.evidence("canonical", 400*mib, 0, 0, 0, 1<<40); refused {
		t.Fatal("refused above the killed size")
	}
	// A warm child that completed above its estimate: counted, staircases raised.
	r.observe("canonical", 100*mib, 5*mib, 4*mib)
	if k.underruns != 1 {
		t.Fatalf("underruns %d; want 1", k.underruns)
	}
	if est, _ := r.estimate("canonical", 100*mib); est != 5*mib {
		t.Fatalf("est(100) after the underrun = %d; want 5 MiB", est/mib)
	}
}

// rollback on the pruned record (R2-4): observations (1, 10), (2, 8), (3, 5),
// retained steps (1, 10) and (3, 5), then a kill at 3: (3, 5) dropped, n_max
// 1, sizes 2 and 3 cold.
func TestCostRecordRollbackOnThePrunedRecord(t *testing.T) {
	r := newCostRecord()
	r.observe("plan", 1, 10, 0)
	r.observe("plan", 2, 8, 0)
	r.observe("plan", 3, 5, 0)
	k := r.kinds["plan"]
	if !reflect.DeepEqual(k.upper, []costStep{{1, 10}}) || !reflect.DeepEqual(k.lower, []costStep{{3, 5}}) {
		t.Fatalf("steps upper %v, lower %v; want (1, 10) and (3, 5)", k.upper, k.lower)
	}
	r.killed("plan", 3, false, costRefusal{})
	if k.nMax != 1 || len(k.lower) != 0 || !reflect.DeepEqual(k.upper, []costStep{{1, 10}}) {
		t.Fatalf("after the kill: n_max %d, upper %v, lower %v; want 1, (1, 10), none", k.nMax, k.upper, k.lower)
	}
	for _, n := range []int64{2, 3} {
		if _, warm := r.estimate("plan", n); warm {
			t.Fatalf("size %d warm after the rollback", n)
		}
	}
	if est, warm := r.estimate("plan", 1); !warm || est != 10 {
		t.Fatalf("est(1) = %d, %v; want 10", est, warm)
	}
}
