package service

import (
	"os"
	"path/filepath"
	"strings"
	"testing"

	"ragflow/internal/server"
)

// TestForkRunnerRefusesAnUnknownImageModel pins T3a P2 (ingestor half):
// newForkRunner refuses an image_model other than stub or cloud by name, before
// it reads the sidecar; cloud passes that check and reaches the next one (the
// missing child_sample_interval).
func TestForkRunnerRefusesAnUnknownImageModel(t *testing.T) {
	t.Cleanup(server.SaveConfig())
	const next = "fork profile: fork_sidecar.child_sample_interval is required"
	for value, refused := range map[string]bool{"bogus": true, "": true, "cloud": false} {
		path := filepath.Join(t.TempDir(), "service_conf.yaml")
		body := "fork_sidecar:\n  python: /usr/bin/python3\n  dir: /nonexistent-sidecar\n  image_model: \"" + value + "\"\n"
		if err := os.WriteFile(path, []byte(body), 0o600); err != nil {
			t.Fatal(err)
		}
		if err := server.Init(path); err != nil {
			t.Fatalf("server.Init: %v", err)
		}
		_, err := newForkRunner()
		if err == nil {
			t.Fatalf("image_model %q: newForkRunner without a sidecar manifest succeeded", value)
		}
		want := "fork profile: fork_sidecar.image_model \"" + value + "\" is neither stub nor cloud"
		if got := err.Error() == want; got != refused {
			t.Fatalf("image_model %q: err = %v; refused by name %v, want %v", value, err, got, refused)
		}
		if !refused && !strings.HasPrefix(err.Error(), next) {
			t.Fatalf("image_model %q: err = %v; want the next check, %q", value, err, next)
		}
	}
}
