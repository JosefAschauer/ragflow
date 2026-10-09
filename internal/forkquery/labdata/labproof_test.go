package labdata

import (
	"encoding/json"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
)

func labTargetsFixture() *LabTargets {
	return &LabTargets{
		MySQL:      LabTarget{Container: "ragflow-go-stack-mysql-go-1", Hostname: "2b54f3d780c3", Network: LabNetwork, IP: "172.20.0.3", Alias: "mysql-go"},
		Qdrant:     LabTarget{Container: "qdrant-go", Hostname: "1aa8ccf6b553", Network: LabNetwork, IP: "172.20.0.2", Alias: "qdrant-go"},
		MinIO:      LabTarget{Container: "ragflow-go-stack-minio-go-1", Hostname: "53e775f2d7d1", Network: LabNetwork, IP: "172.20.0.6", Alias: "minio-go"},
		API:        LabTarget{Container: "ragflow-go-app-api-1", Hostname: "63caf5f86c24", Network: LabNetwork, IP: "172.20.0.7", Alias: "ragflow-api"},
		Production: []string{"172.18.0.11", "172.18.0.4", "172.18.0.6", "172.18.0.3"},
		// The host's interfaces as `ip -4 -o addr` lists them on the host.
		HostAddrs: []string{"127.0.0.1", "192.168.178.30", "172.17.0.1", "172.18.0.1", "172.20.0.1"},
		Database:  "ragflow_go",
	}
}

// containerAddrsFixture is what the importer sees of its own interfaces in a
// container on the lab network: loopback and its own lab address only.
func containerAddrsFixture() []net.IP {
	return []net.IP{net.ParseIP("127.0.0.1"), net.ParseIP("172.20.0.9")}
}

func TestLabTargetsVerifyAcceptsTheLab(t *testing.T) {
	if err := labTargetsFixture().Verify(containerAddrsFixture()); err != nil {
		t.Fatal(err)
	}
}

func TestLabTargetsVerifyRefusesAliases(t *testing.T) {
	cases := map[string]func(*LabTargets){
		"loopback":            func(l *LabTargets) { l.Qdrant.IP = "127.0.0.1" },
		"ipv6 loopback":       func(l *LabTargets) { l.Qdrant.IP = "::1" },
		"unspecified":         func(l *LabTargets) { l.MinIO.IP = "0.0.0.0" },
		"host lan interface":  func(l *LabTargets) { l.Qdrant.IP = "192.168.178.30" },
		"lab bridge gateway":  func(l *LabTargets) { l.MySQL.IP = "172.20.0.1" },
		"docker0":             func(l *LabTargets) { l.MinIO.IP = "172.17.0.1" },
		"production qdrant":   func(l *LabTargets) { l.Qdrant.IP = "172.18.0.11" },
		"production mysql":    func(l *LabTargets) { l.MySQL.IP = "172.18.0.4" },
		"production minio":    func(l *LabTargets) { l.MinIO.IP = "172.18.0.6" },
		"production network":  func(l *LabTargets) { l.Qdrant.Network = "rf_ragflow-network" },
		"no network":          func(l *LabTargets) { l.API.Network = "" },
		"link local":          func(l *LabTargets) { l.API.IP = "169.254.1.1" },
		"shared ip":           func(l *LabTargets) { l.MinIO.IP = l.Qdrant.IP },
		"no hostname":         func(l *LabTargets) { l.MySQL.Hostname = "" },
		"no alias":            func(l *LabTargets) { l.MySQL.Alias = "" },
		"no database":         func(l *LabTargets) { l.Database = "" },
		"bad production list": func(l *LabTargets) { l.Production = []string{"qdrant"} },
		"no production list":  func(l *LabTargets) { l.Production = nil },
		"no host list":        func(l *LabTargets) { l.HostAddrs = nil },
		"bad host list":       func(l *LabTargets) { l.HostAddrs = []string{"host"} },
		"hostname not ip":     func(l *LabTargets) { l.Qdrant.IP = "qdrant-go" },
		"importer's own addr": func(l *LabTargets) { l.API.IP = "172.20.0.9" },
	}
	for name, mutate := range cases {
		l := labTargetsFixture()
		mutate(l)
		if err := l.Verify(containerAddrsFixture()); err == nil {
			t.Errorf("%s: accepted", name)
		}
	}
}

func TestLoadLabTargets(t *testing.T) {
	path := filepath.Join(fastTempDir(t), "targets.json")
	data, _ := json.Marshal(labTargetsFixture())
	if err := os.WriteFile(path, data, 0o600); err != nil {
		t.Fatal(err)
	}
	loaded, err := LoadLabTargets(path)
	if err != nil || !reflect.DeepEqual(loaded, labTargetsFixture()) {
		t.Fatalf("%+v %v", loaded, err)
	}
	if err := loaded.Verify(containerAddrsFixture()); err != nil {
		t.Fatal(err)
	}
}

func TestPeerDialRefusesAnotherPeer(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { w.Write([]byte("ok")) }))
	defer server.Close()
	host, port, _ := net.SplitHostPort(strings.TrimPrefix(server.URL, "http://"))
	good := LabTarget{Container: "c", Hostname: "h", Network: LabNetwork, IP: host, Alias: host}
	if err := ProveTCP(t.Context(), good, port); err != nil {
		t.Fatalf("matching peer refused: %v", err)
	}
	other := good
	other.IP = "127.0.0.2"
	if err := ProveTCP(t.Context(), other, port); err == nil {
		t.Fatal("alias resolving to another address was accepted")
	}
	if _, err := peerDial(good)(t.Context(), "tcp", net.JoinHostPort("localhost", port)); err == nil {
		t.Fatal("dialing a host other than the alias was accepted")
	}
	client := &http.Client{Transport: LabTransport(other)}
	if _, err := client.Get(server.URL); err == nil {
		t.Fatal("transport reached a peer that is not the target")
	}
}
