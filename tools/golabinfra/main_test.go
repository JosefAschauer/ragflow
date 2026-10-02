package main

import (
	"bytes"
	"encoding/json"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"syscall"
	"testing"
	"time"
)

func validModel(t *testing.T) map[string]any {
	t.Helper()
	model, err := decode(topology)
	if err != nil {
		t.Fatal(err)
	}
	return model
}

func TestActualOfflineCompose(t *testing.T) {
	docker, err := exec.LookPath("docker")
	if err != nil {
		t.Skip("Docker CLI unavailable; no daemon needed")
	}
	cmd := exec.Command(docker, "compose", "--env-file", "/dev/null", "-f", "../../docker/compose.go-stack.yml", "config", "--format", "json")
	// Curated environment avoids shared .env and inherited Compose overrides.
	cmd.Env = []string{"PATH=" + os.Getenv("PATH"), "HOME=" + t.TempDir()}
	services := validModel(t)["services"].(map[string]any)
	for key, name := range map[string]string{"GOLAB_MYSQL_IMAGE": "mysql-go", "GOLAB_MINIO_IMAGE": "minio-go", "GOLAB_NATS_IMAGE": "nats-go", "GOLAB_KVROCKS_IMAGE": "kvrocks-go"} {
		cmd.Env = append(cmd.Env, key+"="+services[name].(map[string]any)["image"].(string))
	}
	data, err := cmd.Output()
	if err != nil {
		t.Fatal("offline Compose rendering failed", err)
	}
	if _, err := validateCompose(data); err != nil {
		t.Fatal(err)
	}
}

func TestImageEnvironmentOverride(t *testing.T) {
	data, _ := json.Marshal(validModel(t))
	images, err := validateCompose(data)
	if err != nil {
		t.Fatal(err)
	}
	pins := "GOLAB_MYSQL_IMAGE=" + images["mysql-go"] + "\nGOLAB_MINIO_IMAGE=" + images["minio-go"] + "\nGOLAB_NATS_IMAGE=" + images["nats-go"] + "\nGOLAB_KVROCKS_IMAGE=" + images["kvrocks-go"] + "\n"
	if err := validateImagePins([]byte(pins), images); err != nil {
		t.Fatal(err)
	}
	images["mysql-go"] = "mysql@sha256:" + strings.Repeat("b", 64)
	if err := validateImagePins([]byte(pins), images); err == nil {
		t.Fatal("inherited image override accepted")
	}
}

func TestAdvisorPins(t *testing.T) {
	model := validModel(t)
	wanted := map[string]string{
		"mysql-go":   "mysql@sha256:2764fe573c51062d1eadd39a78cc60aa85359bffec2451b7a9660f531bcfb53e",
		"minio-go":   "pgsty/minio@sha256:a72bf37c235a83a73890d2a46c5b36801fed61c335175e0396070bf84a8bbb98",
		"nats-go":    "nats@sha256:bbfbb6c4cdaeb8a2e3ca57d3de30463a66a6c5181f324f3b680bcf858833d377",
		"kvrocks-go": "apache/kvrocks@sha256:9e632c317c83c80d92f1c9d22ac6aa9f64d149e1f04ff2af5f15a5768a01c4b7",
	}
	services := model["services"].(map[string]any)
	for name, image := range wanted {
		if services[name].(map[string]any)["image"] != image {
			t.Fatalf("wrong advisor pin for %s", name)
		}
	}
	services["minio-go"].(map[string]any)["image"] = strings.Replace(wanted["minio-go"], "pgsty/minio", "pgsty/silo", 1)
	data, _ := json.Marshal(model)
	if _, err := validateCompose(data); err == nil {
		t.Fatal("incorrect MinIO repository accepted")
	}
}

func TestGenerateFreshPrivateConfigs(t *testing.T) {
	dest := t.TempDir()
	repo, err := filepath.Abs("../..")
	if err != nil {
		t.Fatal(err)
	}
	if err := generatePrivate(repo, dest); err != nil {
		t.Fatal(err)
	}
	var passwords [][]byte
	user, err := os.ReadFile(filepath.Join(dest, "secrets/infra/minio-user"))
	if err != nil {
		t.Fatal(err)
	}
	user = bytes.TrimSpace(user)
	if len(user) < 16 || len(user) > 20 || strings.Trim(string(user), "0123456789abcdef") != "" {
		t.Fatal("incompatible S3 access key")
	}
	for _, name := range []string{"mysql-password", "mysql-root-password", "minio-password", "kvrocks-password", "clickhouse-password"} {
		path := filepath.Join(dest, "secrets/infra", name)
		if err := validatePath(path, true, false, false); err != nil {
			t.Fatal(err)
		}
		value, err := os.ReadFile(path)
		if err != nil {
			t.Fatal(err)
		}
		if len(bytes.TrimSpace(value)) != 48 {
			t.Fatal("unexpected credential length")
		}
		for _, previous := range passwords {
			if bytes.Equal(value, previous) {
				t.Fatal("reused credential")
			}
		}
		passwords = append(passwords, value)
	}
	conf, err := os.ReadFile(filepath.Join(dest, "service_conf.go-lab.yaml"))
	if err != nil {
		t.Fatal(err)
	}
	if bytes.Contains(conf, []byte("{{")) || bytes.Contains(conf, []byte("infini_rag_flow")) {
		t.Fatal("unrendered or default credential config")
	}
	if !bytes.Contains(conf, []byte("host: kvrocks-go:6379")) || !bytes.Contains(conf, []byte("doc_engine: qdrant")) {
		t.Fatal("incorrect endpoint/engine")
	}
	if err := generatePrivate(repo, dest); err == nil {
		t.Fatal("private configs overwritten")
	}
	after, _ := os.ReadFile(filepath.Join(dest, "service_conf.go-lab.yaml"))
	if !bytes.Equal(after, conf) {
		t.Fatal("config changed on refused regeneration")
	}
}

func TestIsolationPolicy(t *testing.T) {
	data, _ := json.Marshal(validModel(t))
	if _, err := validateCompose(data); err != nil {
		t.Fatal(err)
	}
	tests := map[string]func(map[string]any, map[string]any){
		"production network": func(m, s map[string]any) { s["networks"] = map[string]any{"rf_default": nil} },
		"host network":       func(m, s map[string]any) { s["network_mode"] = "host" },
		"production storage": func(m, s map[string]any) {
			s["volumes"].([]any)[0].(map[string]any)["source"] = "/home/jo/rf/ragflow_p1"
		},
		"named production volume": func(m, s map[string]any) { s["volumes"].([]any)[0].(map[string]any)["type"] = "volume" },
		"host aliases":            func(m, s map[string]any) { s["extra_hosts"] = []any{"prod:host-gateway"} },
		"published port": func(m, s map[string]any) {
			s["ports"] = []any{map[string]any{"target": 3306, "published": "3306", "host_ip": "127.0.0.1"}}
		},
		"override environment": func(m, s map[string]any) { s["environment"].(map[string]any)["RAGFLOW_MYSQL_HOST"] = "production" },
		"plaintext credential": func(m, s map[string]any) { s["environment"].(map[string]any)["MYSQL_PASSWORD"] = "test" },
		"shared env file":      func(m, s map[string]any) { s["env_file"] = []any{"/home/jo/rf/.env"} },
		"unbounded logs":       func(m, s map[string]any) { delete(s, "logging") },
		"swap":                 func(m, s map[string]any) { s["memswap_limit"] = "6442450944" },
		"memory override":      func(m, s map[string]any) { s["mem_limit"] = "17179869184" },
		"cpu override":         func(m, s map[string]any) { s["cpus"] = float64(20) },
		"no IO limit":          func(m, s map[string]any) { delete(s, "blkio_config") },
		"pull automatically":   func(m, s map[string]any) { s["pull_policy"] = "always" },
		"floating image":       func(m, s map[string]any) { s["image"] = "mysql:8.4" },
		"unapproved digest":    func(m, s map[string]any) { s["image"] = "mysql@sha256:" + strings.Repeat("b", 64) },
		"wrong repository":     func(m, s map[string]any) { s["image"] = "nats@sha256:" + strings.Repeat("a", 64) },
		"app profile": func(m, s map[string]any) {
			m["services"].(map[string]any)["app"] = map[string]any{"profiles": []any{"disabled"}}
		},
		"project override": func(m, s map[string]any) { m["name"] = "rf" },
		"network override": func(m, s map[string]any) {
			m["networks"].(map[string]any)["qdrant-go-private"].(map[string]any)["name"] = "production"
		},
		"external false": func(m, s map[string]any) {
			m["networks"].(map[string]any)["qdrant-go-private"].(map[string]any)["external"] = false
		},
		"auto-create path": func(m, s map[string]any) {
			s["volumes"].([]any)[0].(map[string]any)["bind"].(map[string]any)["create_host_path"] = true
		},
		"writable secret": func(m, s map[string]any) { s["volumes"].([]any)[1].(map[string]any)["read_only"] = false },
		"privileged":      func(m, s map[string]any) { s["privileged"] = true },
		"docker socket":   func(m, s map[string]any) { s["volumes"].([]any)[0].(map[string]any)["source"] = "/var/run/docker.sock" },
	}
	for name, change := range tests {
		t.Run(name, func(t *testing.T) {
			m := validModel(t)
			s := m["services"].(map[string]any)["mysql-go"].(map[string]any)
			change(m, s)
			data, _ := json.Marshal(m)
			if _, err := validateCompose(data); err == nil {
				t.Fatal("unsafe topology accepted")
			}
		})
	}
}

func TestKvrocksHealthcheckPolicy(t *testing.T) {
	changes := map[string]func(map[string]any){
		"wrong port": func(service map[string]any) {
			test := service["healthcheck"].(map[string]any)["test"].([]any)
			test[1] = strings.ReplaceAll(test[1].(string), "-p 6379", "-p 6666")
		},
		"NOAUTH accepted": func(service map[string]any) {
			test := service["healthcheck"].(map[string]any)["test"].([]any)
			test[1] = strings.ReplaceAll(test[1].(string), `[ "$$reply" = PONG ]`, `printf '%s\n' "$$reply" | grep -E '(PONG|NOAUTH)'`)
		},
		"missing secret mount": func(service map[string]any) {
			volumes := service["volumes"].([]any)
			for i, volume := range volumes {
				if volume.(map[string]any)["target"] == "/run/secrets/kvrocks-password" {
					service["volumes"] = append(volumes[:i], volumes[i+1:]...)
					return
				}
			}
			t.Fatal("frozen topology lacks password mount")
		},
		"inherited healthcheck": func(service map[string]any) { delete(service, "healthcheck") },
	}
	for name, change := range changes {
		t.Run(name, func(t *testing.T) {
			model := validModel(t)
			change(model["services"].(map[string]any)["kvrocks-go"].(map[string]any))
			data, err := json.Marshal(model)
			if err != nil {
				t.Fatal(err)
			}
			if _, err := validateCompose(data); err == nil {
				t.Fatal("unsafe Kvrocks healthcheck accepted")
			}
		})
	}
}

func TestKvrocksHealthcheckShell(t *testing.T) {
	service := validModel(t)["services"].(map[string]any)["kvrocks-go"].(map[string]any)
	test := service["healthcheck"].(map[string]any)["test"].([]any)
	if test[0] != "CMD-SHELL" {
		t.Fatal("healthcheck must run in a shell")
	}
	// Docker reduces Compose's escaped dollars before invoking /bin/sh.
	command := strings.ReplaceAll(test[1].(string), "$$", "$")
	for _, tc := range []struct {
		name    string
		reply   string
		exit    string
		secret  string
		missing bool
		wantOK  bool
	}{
		{name: "authenticated PONG", reply: "PONG", exit: "0", secret: "fixture-password\n", wantOK: true},
		{name: "NOAUTH", reply: "NOAUTH Authentication required.", exit: "0", secret: "fixture-password\n"},
		{name: "extra reply", reply: "PONG\nNOAUTH", exit: "0", secret: "fixture-password\n"},
		{name: "wrong reply", reply: "not PONG", exit: "0", secret: "fixture-password\n"},
		{name: "client failure with PONG", reply: "PONG", exit: "1", secret: "fixture-password\n"},
		{name: "missing secret", reply: "PONG", exit: "0", missing: true},
		{name: "empty secret", reply: "PONG", exit: "0"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			dir := t.TempDir()
			secret := filepath.Join(dir, "password")
			if !tc.missing {
				if err := os.WriteFile(secret, []byte(tc.secret), 0600); err != nil {
					t.Fatal(err)
				}
			}
			// The stub requires authentication through the environment and exact
			// nonsecret argv, independently of the simulated client reply/status.
			stub := "#!/bin/sh\n" +
				"[ \"$REDISCLI_AUTH\" = fixture-password ] || exit 8\n" +
				"[ \"$#\" = 5 ] && [ \"$*\" = '-h 127.0.0.1 -p 6379 PING' ] || exit 9\n" +
				"printf '%s\\n' \"$PROBE_REPLY\"\nexit \"$PROBE_EXIT\"\n"
			if err := os.WriteFile(filepath.Join(dir, "redis-cli"), []byte(stub), 0700); err != nil {
				t.Fatal(err)
			}
			cmd := exec.Command("/bin/sh", "-c", strings.ReplaceAll(command, "/run/secrets/kvrocks-password", secret))
			cmd.Env = []string{"PATH=" + dir + ":/usr/bin:/bin", "PROBE_REPLY=" + tc.reply, "PROBE_EXIT=" + tc.exit}
			output, err := cmd.CombinedOutput()
			if (err == nil) != tc.wantOK {
				t.Fatalf("healthcheck success=%v, want %v: %s", err == nil, tc.wantOK, output)
			}
			if bytes.Contains(output, []byte("fixture-password")) {
				t.Fatal("healthcheck exposed credential")
			}
		})
	}
}

func TestRequiredPaths(t *testing.T) {
	dir := t.TempDir()
	file := filepath.Join(dir, "private")
	if err := validatePath(file, true, false, false); err == nil {
		t.Fatal("missing file accepted")
	}
	if err := writeExclusive(file, []byte("test-value\n")); err != nil {
		t.Fatal(err)
	}
	if err := validatePath(file, true, false, false); err != nil {
		t.Fatal(err)
	}
	if err := writeExclusive(file, []byte("replacement")); err == nil {
		t.Fatal("overwrote existing private file")
	}
	if err := os.Chmod(file, 0644); err != nil {
		t.Fatal(err)
	}
	if err := validatePath(file, true, false, false); err == nil {
		t.Fatal("public credential file accepted")
	}
	if err := os.Chmod(file, 0600); err != nil {
		t.Fatal(err)
	}
	link := filepath.Join(dir, "link")
	if err := os.Symlink(file, link); err != nil {
		t.Fatal(err)
	}
	if err := validatePath(link, true, false, false); err == nil {
		t.Fatal("symlink accepted")
	}
	parent := filepath.Join(dir, "parent")
	if err := os.Symlink(dir, parent); err != nil {
		t.Fatal(err)
	}
	if err := validatePath(filepath.Join(parent, "private"), true, false, false); err == nil {
		t.Fatal("symlink ancestor accepted")
	}
	empty := filepath.Join(dir, "empty")
	if err := os.WriteFile(empty, nil, 0600); err != nil {
		t.Fatal(err)
	}
	if err := validatePath(empty, true, false, false); err == nil {
		t.Fatal("empty credential accepted")
	}
	if err := validatePath(file, false, true, false); err == nil {
		t.Fatal("file accepted as data directory")
	}
	hardlink := filepath.Join(dir, "hardlink")
	if err := os.Link(file, hardlink); err != nil {
		t.Fatal(err)
	}
	if err := validatePath(file, true, false, false); err == nil {
		t.Fatal("hardlinked private file accepted")
	}
}

// Synthetic metadata exercises the exact mount without touching /mnt/backup.
type backupMountInfo struct {
	mode os.FileMode
	stat any
}

func (i backupMountInfo) Name() string       { return "backup" }
func (i backupMountInfo) Size() int64        { return 1 }
func (i backupMountInfo) Mode() os.FileMode  { return i.mode }
func (i backupMountInfo) ModTime() time.Time { return time.Time{} }
func (i backupMountInfo) IsDir() bool        { return i.mode.IsDir() }
func (i backupMountInfo) Sys() any           { return i.stat }

func TestAcknowledgedBackupMount(t *testing.T) {
	info := backupMountInfo{os.ModeDir | 0777, &syscall.Stat_t{Uid: 0}}
	if !isAcknowledgedBackupMount(dataDir+"/mysql", "/mnt/backup", info, true) {
		t.Fatal("acknowledged exact root-owned real backup directory rejected")
	}
	for _, tc := range []struct {
		name, path, ancestor string
		info                 backupMountInfo
		acknowledged         bool
	}{
		{"default strict", dataDir + "/mysql", "/mnt/backup", info, false},
		{"other ancestor", dataDir + "/mysql", "/mnt", info, true},
		{"child directory", dataDir + "/mysql", dataDir, info, true},
		{"mount as target", "/mnt/backup", "/mnt/backup", info, true},
		{"other backup child", "/mnt/backup/other/mysql", "/mnt/backup", info, true},
		{"similar lab name", dataDir + "-other/mysql", "/mnt/backup", info, true},
		{"unclean path", dataDir + "/../other/mysql", "/mnt/backup", info, true},
		{"foreign owner", dataDir + "/mysql", "/mnt/backup", backupMountInfo{os.ModeDir | 0777, &syscall.Stat_t{Uid: 1000}}, true},
		{"unknown owner", dataDir + "/mysql", "/mnt/backup", backupMountInfo{os.ModeDir | 0777, nil}, true},
		{"symlink", dataDir + "/mysql", "/mnt/backup", backupMountInfo{os.ModeSymlink | 0777, &syscall.Stat_t{Uid: 0}}, true},
		{"regular file", dataDir + "/mysql", "/mnt/backup", backupMountInfo{0777, &syscall.Stat_t{Uid: 0}}, true},
		{"other writable mode", dataDir + "/mysql", "/mnt/backup", backupMountInfo{os.ModeDir | 0757, &syscall.Stat_t{Uid: 0}}, true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			if isAcknowledgedBackupMount(tc.path, tc.ancestor, tc.info, tc.acknowledged) {
				t.Fatal("unapproved exception accepted")
			}
		})
	}
}

func TestAcknowledgmentPreservesPathProtection(t *testing.T) {
	parent := filepath.Join(t.TempDir(), "parent")
	child := filepath.Join(parent, "child")
	if err := os.MkdirAll(child, 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.Chmod(parent, 0777); err != nil {
		t.Fatal(err)
	}
	if err := validatePath(child, false, true, true); err == nil {
		t.Fatal("arbitrary world-writable ancestor accepted")
	}
	if err := os.Chmod(parent, 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.Chmod(child, 0777); err != nil {
		t.Fatal(err)
	}
	if err := validatePath(child, false, true, true); err == nil {
		t.Fatal("world-writable child accepted")
	}
	if err := os.Chmod(child, 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.Mkdir(filepath.Join(child, "nested"), 0700); err != nil {
		t.Fatal(err)
	}
	link := filepath.Join(parent, "link")
	if err := os.Symlink(child, link); err != nil {
		t.Fatal(err)
	}
	if err := validatePath(link, false, true, true); err == nil {
		t.Fatal("symlink accepted with acknowledgment")
	}
	if err := validatePath(filepath.Join(link, "nested"), false, true, true); err == nil {
		t.Fatal("symlink ancestor accepted with acknowledgment")
	}
	file := filepath.Join(parent, "private")
	if err := os.WriteFile(file, []byte("synthetic\n"), 0644); err != nil {
		t.Fatal(err)
	}
	if err := validatePath(file, true, false, true); err == nil {
		t.Fatal("public private file accepted with acknowledgment")
	}
}

func TestSecretDirectoryRestrictions(t *testing.T) {
	dir := t.TempDir()
	if err := os.Chmod(dir, 0700); err != nil {
		t.Fatal(err)
	}
	if err := validatePrivateDir(dir); err != nil {
		t.Fatal(err)
	}
	info, err := os.Lstat(dir)
	if err != nil {
		t.Fatal(err)
	}
	// Exercise owner rejection without changing any real filesystem ownership.
	if err := checkPrivateDir(info, os.Getuid()+1); err == nil {
		t.Fatal("foreign owner accepted")
	}
	if err := os.Chmod(dir, 0750); err != nil {
		t.Fatal(err)
	}
	if err := validatePrivateDir(dir); err == nil {
		t.Fatal("nonprivate directory accepted")
	}
	repo, err := filepath.Abs("../..")
	if err != nil {
		t.Fatal(err)
	}
	dest := t.TempDir()
	if err := os.Mkdir(filepath.Join(dest, "secrets"), 0750); err != nil {
		t.Fatal(err)
	}
	if err := generatePrivate(repo, dest); err == nil {
		t.Fatal("generator accepted public secrets parent")
	}
	if _, err := os.Lstat(filepath.Join(dest, "secrets/infra")); !os.IsNotExist(err) {
		t.Fatal("infra created under invalid parent")
	}
}

func TestRenderFailureCreatesNoOutputs(t *testing.T) {
	repo := t.TempDir()
	configs := filepath.Join(repo, "docker/config_go")
	if err := os.MkdirAll(configs, 0700); err != nil {
		t.Fatal(err)
	}
	for _, name := range []string{"service_conf.go-lab.yaml.tmpl", "kvrocks-go.conf.tmpl", "nats-go.conf"} {
		value := "valid\n"
		if name == "kvrocks-go.conf.tmpl" {
			value = "{{.MissingCredential}}\n"
		}
		if err := os.WriteFile(filepath.Join(configs, name), []byte(value), 0600); err != nil {
			t.Fatal(err)
		}
	}
	dest := t.TempDir()
	if err := generatePrivate(repo, dest); err == nil {
		t.Fatal("missing template key accepted")
	}
	entries, err := os.ReadDir(dest)
	if err != nil {
		t.Fatal(err)
	}
	if len(entries) != 0 {
		t.Fatal("render failure created outputs")
	}
}

func TestBudget(t *testing.T) {
	const gib = uint64(1 << 30)
	if err := checkBudget(100*gib, 30*gib, 16*gib, true); err != nil {
		t.Fatal(err)
	}
	for _, facts := range []struct {
		data, root, ram uint64
		separate        bool
	}{{99, 30, 16, true}, {100, 29, 16, true}, {100, 30, 15, true}, {100, 30, 16, false}} {
		if err := checkBudget(facts.data*gib, facts.root*gib, facts.ram*gib, facts.separate); err == nil {
			t.Fatal("insufficient budget accepted")
		}
	}
}

func TestNoCredentialLeak(t *testing.T) {
	m := validModel(t)
	s := m["services"].(map[string]any)["mysql-go"].(map[string]any)
	s["environment"].(map[string]any)["MYSQL_PASSWORD"] = "DO_NOT_PRINT_THIS"
	data, _ := json.Marshal(m)
	_, err := validateCompose(data)
	if err == nil || strings.Contains(err.Error(), "DO_NOT_PRINT_THIS") {
		t.Fatal("unsafe error reporting")
	}
}
