package service

import (
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"testing"

	"ragflow/internal/server"
)

// newForkRunner refuses fork_sidecar.canonical_lookahead_slots above the
// slotted lock's slot count at start-up, before it reads the sidecar; at the
// bound it goes on (and here fails on the missing manifest).
func TestForkRunnerRefusesMoreLookaheadSlotsThanTheLockHas(t *testing.T) {
	t.Cleanup(server.SaveConfig())
	for slots, refused := range map[int]bool{8: false, 9: true} {
		path := filepath.Join(t.TempDir(), "service_conf.yaml")
		body := "fork_sidecar:\n  python: /usr/bin/python3\n  dir: /nonexistent-sidecar\n  canonical_parallel: 2\n" +
			"  canonical_lookahead_slots: " + strconv.Itoa(slots) + "\n"
		if err := os.WriteFile(path, []byte(body), 0o600); err != nil {
			t.Fatal(err)
		}
		if err := server.Init(path); err != nil {
			t.Fatalf("server.Init: %v", err)
		}
		_, err := newForkRunner()
		if err == nil {
			t.Fatalf("%d slots: newForkRunner without a sidecar manifest succeeded", slots)
		}
		if got := strings.Contains(err.Error(), "canonical_lookahead_slots 9 must not exceed 8"); got != refused {
			t.Fatalf("%d slots: err = %v; refused by the slot bound %v, want %v", slots, err, got, refused)
		}
	}
}
