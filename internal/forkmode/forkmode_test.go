package forkmode

import "testing"

// Fork mode is on for the qdrant engine only; an undecided process answers
// on (the fork-table reads run, so it never answers "no fork profile" for a
// dataset that has one); Set restores the previous state.
func TestInitAndUnsetMode(t *testing.T) {
	previous := mode.Load()
	t.Cleanup(func() { mode.Store(previous) })

	mode.Store(unset)
	if !Enabled() {
		t.Error("unset mode = off; want on (fail closed)")
	}
	for engine, want := range map[string]bool{"qdrant": true, "elasticsearch": false, "infinity": false, "": false, "Qdrant": false} {
		Init(engine)
		if Enabled() != want {
			t.Errorf("Init(%q): Enabled = %v; want %v", engine, Enabled(), want)
		}
	}
	Init("qdrant")
	restore := Set(false)
	if Enabled() {
		t.Error("Set(false): Enabled = true")
	}
	restore()
	if !Enabled() {
		t.Error("restore did not bring back fork mode on")
	}
}

// On answers true only for a mode decided on: unset and off are both false.
func TestOnIsTrueOnlyWhenDecidedOn(t *testing.T) {
	previous := mode.Load()
	t.Cleanup(func() { mode.Store(previous) })

	mode.Store(unset)
	if On() {
		t.Error("unset mode: On = true; want false")
	}
	Init("elasticsearch")
	if On() {
		t.Error("off mode: On = true; want false")
	}
	Init("qdrant")
	if !On() {
		t.Error("on mode: On = false; want true")
	}
}
