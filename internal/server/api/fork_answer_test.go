package api

import (
	"encoding/json"
	"reflect"
	"strings"
	"testing"
	"time"

	"ragflow/internal/forkanswer"
	"ragflow/internal/server/config"
)

// A-S1 and A-C2: without fork_sidecar.answer nothing starts and the answerer
// is nil (fork chats stay refused); with it, the pool runs canonical_answer.py
// under the answer bounds and the query pool's lifetimes, its start frame
// allows the gateway first, then answer.endpoints, and names the lab database
// as answer.db_user without a password.
func TestForkAnswerWiring(t *testing.T) {
	answer, stop, err := startForkAnswer(&config.Config{}, nil)
	if err != nil || answer != nil || stop == nil {
		t.Fatalf("startForkAnswer without fork_sidecar.answer = %v, %v", answer, err)
	}
	stop()

	sidecar := config.ForkSidecarConfig{Python: "/lab-python/bin/python", Dir: "/sidecar", Env: []string{"RAGFLOW_SYMBOL_MAP_PATHS=/config/symbol_maps/a.json"},
		QdrantTextSparse: config.ForkQdrantTextSparse{SparseModel: "token", SparseVocabSize: 1 << 32, TextIndexTokenizer: "multilingual"},
		Answer: config.ForkAnswerConfig{Workers: 1, Queue: 2, StartupBudget: 120 * time.Second, Timeout: 3600 * time.Second,
			QueueTimeout: 900 * time.Second, DrainTimeout: 120 * time.Second, MaxRSSBytes: 3456 << 20, Endpoints: []config.ForkEndpoint{{Host: "model-egress", Port: 18080}, {Host: "openrouter.ai", Port: 443}},
			DBUser: "golab_answer", DBMaxConnections: 4}}
	mysql := config.MySQLConfig{Host: "mysql-go", Port: 3306, DatabaseName: "ragflow_go", User: "root", Password: "secret", MaxConnections: 50}
	cfg, start := forkAnswerPoolConfig(sidecar, mysql, 41234)
	if cfg.Executable != "/lab-python/bin/python" || !reflect.DeepEqual(cfg.Args, []string{"-B", "/sidecar/canonical_answer.py"}) ||
		cfg.Dir != "/sidecar" || !reflect.DeepEqual(cfg.Env, sidecar.Env) || cfg.Workers != 1 || cfg.Queue != 2 ||
		cfg.QueueTimeout != 900*time.Second ||
		cfg.StartupBudget != 120*time.Second || cfg.MaxRSSBytes != 3456<<20 || cfg.RSSInterval != forkWorkerRSSInterval ||
		cfg.StopGrace != forkWorkerStopGrace || cfg.RestartBackoff != forkWorkerRestartBackoff ||
		cfg.MaxRestartBackoff != forkWorkerMaxRestartBackoff {
		t.Fatalf("pool config = %+v", cfg)
	}
	frame, err := start.Frame()
	if err != nil {
		t.Fatal(err)
	}
	want := `{"allow":[["127.0.0.1",41234],["model-egress",18080],["openrouter.ai",443]],` +
		`"database":{"host":"mysql-go","port":3306,"name":"ragflow_go","user":"golab_answer","max_connections":4},` +
		`"gateway_url":"http://127.0.0.1:41234",` +
		`"settings":{"qdrant":{"sparse_model":"token","sparse_vocab_size":4294967296,"text_index_tokenizer":"multilingual"}},"type":"start"}`
	if string(frame) != want {
		t.Errorf("start frame %s\nwant %s", frame, want)
	}
	if strings.Contains(string(frame), "secret") || strings.Contains(string(frame), "root") {
		t.Errorf("the api's own database credentials reach the start frame: %s", frame)
	}
	var keys map[string]json.RawMessage
	_ = json.Unmarshal(frame, &keys)
	if len(keys) != 5 {
		t.Errorf("start frame keys %v", keys)
	}
	pool, err := forkanswer.NewPool(cfg, start)
	if err != nil {
		t.Fatalf("NewPool refuses the composed config: %v", err)
	}
	pool.Stop()
}
