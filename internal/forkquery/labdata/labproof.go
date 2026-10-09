package labdata

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"net"
	"net/http"
	"os"
	"strings"
	"sync"
	"time"

	"github.com/go-sql-driver/mysql"
)

// LabNetwork is the only network a lab endpoint may be on.
const LabNetwork = "ragflow-go-lab_qdrant-go-private"

// LabTarget is one lab container as docker inspect reports it on LabNetwork.
type LabTarget struct {
	Container string `json:"container"`
	Hostname  string `json:"hostname"`
	Network   string `json:"network"`
	IP        string `json:"ip"`
	// Alias is the DNS name the importer dials on the lab network; it must
	// resolve to IP.
	Alias string `json:"alias"`
}

// LabTargets is the positive identification of the lab, produced by the main
// session with docker inspect (see the report for the command) and read by
// the importer. Production lists the addresses of the production containers
// (qdrant, rf-mysql-1, rf-minio-1, ragflow_test); HostAddrs the host's own
// interface addresses (ip -4 -o addr), which the importer cannot see from
// inside its container. A target equal to any of them is refused.
type LabTargets struct {
	MySQL      LabTarget `json:"mysql"`
	Qdrant     LabTarget `json:"qdrant"`
	MinIO      LabTarget `json:"minio"`
	API        LabTarget `json:"api"`
	Production []string  `json:"production"`
	HostAddrs  []string  `json:"host_addrs"`
	// Database is the lab database name MySQL must answer.
	Database string `json:"database"`
}

// LoadLabTargets reads the targets file.
func LoadLabTargets(path string) (*LabTargets, error) {
	data, err := os.ReadFile(path)
	if err != nil {
		return nil, err
	}
	var t LabTargets
	if err := json.Unmarshal(data, &t); err != nil {
		return nil, fmt.Errorf("lab targets %s: %w", path, err)
	}
	return &t, nil
}

func (t *LabTargets) all() []*LabTarget {
	return []*LabTarget{&t.MySQL, &t.Qdrant, &t.MinIO, &t.API}
}

// Verify refuses every target that is not a positively identified lab
// container: a target must name a container, a hostname, LabNetwork and an IP;
// the IP must be a unicast address that is not loopback, link-local,
// unspecified, a host interface address (the file's HostAddrs plus localAddrs,
// the importer's own interfaces; the lab bridge gateway 172.20.0.1 is one of
// the host's) or a production address; no two targets share an address.
func (t *LabTargets) Verify(localAddrs []net.IP) error {
	if t.Database == "" {
		return errors.New("lab targets: database is empty")
	}
	if len(t.Production) == 0 || len(t.HostAddrs) == 0 {
		return errors.New("lab targets: the production and host address lists are required")
	}
	production := map[string]bool{}
	for _, ip := range t.Production {
		parsed := net.ParseIP(ip)
		if parsed == nil {
			return fmt.Errorf("lab targets: production address %q is not an IP", ip)
		}
		production[parsed.String()] = true
	}
	hostAddrs := append([]net.IP{}, localAddrs...)
	for _, ip := range t.HostAddrs {
		parsed := net.ParseIP(ip)
		if parsed == nil {
			return fmt.Errorf("lab targets: host address %q is not an IP", ip)
		}
		hostAddrs = append(hostAddrs, parsed)
	}
	seen := map[string]string{}
	for _, target := range t.all() {
		if target.Container == "" || target.Hostname == "" || target.IP == "" || target.Alias == "" {
			return fmt.Errorf("lab targets: %+v is incomplete", *target)
		}
		if target.Network != LabNetwork {
			return fmt.Errorf("lab targets: %s is on network %q, not %q", target.Container, target.Network, LabNetwork)
		}
		ip := net.ParseIP(target.IP)
		if ip == nil || ip.To4() == nil {
			return fmt.Errorf("lab targets: %s address %q is not an IPv4 address", target.Container, target.IP)
		}
		if ip.IsLoopback() || ip.IsUnspecified() || ip.IsLinkLocalUnicast() || ip.IsMulticast() {
			return fmt.Errorf("lab targets: %s address %s is not a container address", target.Container, ip)
		}
		for _, local := range hostAddrs {
			if local.Equal(ip) {
				return fmt.Errorf("lab targets: %s address %s is a local interface address", target.Container, ip)
			}
		}
		if production[ip.String()] {
			return fmt.Errorf("lab targets: %s address %s is a production address", target.Container, ip)
		}
		if other, dup := seen[ip.String()]; dup && other != target.Container {
			return fmt.Errorf("lab targets: %s and %s share address %s", other, target.Container, ip)
		}
		seen[ip.String()] = target.Container
	}
	return nil
}

// LocalAddrs lists this host's interface addresses.
func LocalAddrs() ([]net.IP, error) {
	addrs, err := net.InterfaceAddrs()
	if err != nil {
		return nil, err
	}
	var ips []net.IP
	for _, a := range addrs {
		if n, ok := a.(*net.IPNet); ok {
			ips = append(ips, n.IP)
		}
	}
	return ips, nil
}

// peerDial dials host:port only when host resolves to exactly the expected
// IP, and refuses the connection unless the peer address is that IP.
func peerDial(target LabTarget) func(ctx context.Context, network, addr string) (net.Conn, error) {
	expected := net.ParseIP(target.IP)
	return func(ctx context.Context, network, addr string) (net.Conn, error) {
		host, port, err := net.SplitHostPort(addr)
		if err != nil {
			return nil, err
		}
		if host != target.Alias && host != target.IP {
			return nil, fmt.Errorf("lab proof: %s: dialing %q, expected %q", target.Container, host, target.Alias)
		}
		resolved, err := net.DefaultResolver.LookupIPAddr(ctx, host)
		if err != nil {
			return nil, fmt.Errorf("lab proof: resolve %s: %w", host, err)
		}
		if len(resolved) != 1 || !resolved[0].IP.Equal(expected) {
			return nil, fmt.Errorf("lab proof: %s resolves to %v, expected %s", host, resolved, expected)
		}
		dialer := &net.Dialer{Timeout: 10 * time.Second}
		conn, err := dialer.DialContext(ctx, "tcp", net.JoinHostPort(expected.String(), port))
		if err != nil {
			return nil, err
		}
		peer, ok := conn.RemoteAddr().(*net.TCPAddr)
		if !ok || !peer.IP.Equal(expected) {
			conn.Close()
			return nil, fmt.Errorf("lab proof: peer %v is not %s", conn.RemoteAddr(), expected)
		}
		return conn, nil
	}
}

// LabTransport is an HTTP transport bound to one lab target.
func LabTransport(target LabTarget) http.RoundTripper {
	return &http.Transport{DialContext: peerDial(target), MaxIdleConns: 4, IdleConnTimeout: time.Minute}
}

var (
	labDialOnce sync.Once
	labDialMu   sync.Mutex
	labDials    = map[string]func(ctx context.Context, network, addr string) (net.Conn, error){}
)

// labDSN registers a peer-checked dialer for the MySQL target under the
// driver network "labpeer" and returns the DSN that uses it.
func labDSN(target LabTarget, user, password, database string) string {
	labDialOnce.Do(func() {
		mysql.RegisterDialContext("labpeer", func(ctx context.Context, addr string) (net.Conn, error) {
			labDialMu.Lock()
			dial := labDials[addr]
			labDialMu.Unlock()
			if dial == nil {
				return nil, fmt.Errorf("lab proof: no dialer for %s", addr)
			}
			return dial(ctx, "tcp", addr)
		})
	})
	addr := net.JoinHostPort(target.Alias, "3306")
	labDialMu.Lock()
	labDials[addr] = peerDial(target)
	labDialMu.Unlock()
	cfg := mysql.NewConfig()
	cfg.User, cfg.Passwd, cfg.Net, cfg.Addr, cfg.DBName = user, password, "labpeer", addr, database
	cfg.ParseTime = true
	cfg.Loc = time.Local
	cfg.Params = map[string]string{"charset": "utf8mb4"}
	return cfg.FormatDSN()
}

// ProveMySQL checks that the connected server answers the lab database and
// the inspected container hostname.
func ProveMySQL(ctx context.Context, db *sql.DB, t *LabTargets) error {
	var database, hostname string
	if err := db.QueryRowContext(ctx, "SELECT DATABASE(), @@hostname").Scan(&database, &hostname); err != nil {
		return fmt.Errorf("lab proof: mysql: %w", err)
	}
	if database != t.Database {
		return fmt.Errorf("lab proof: mysql database is %q, expected %q", database, t.Database)
	}
	if !strings.EqualFold(hostname, t.MySQL.Hostname) {
		return fmt.Errorf("lab proof: mysql hostname is %q, expected %q", hostname, t.MySQL.Hostname)
	}
	return nil
}

// ProveTCP opens one connection to the target's port through the peer-checked
// dialer and closes it: the proof that the alias is that container.
func ProveTCP(ctx context.Context, target LabTarget, port string) error {
	conn, err := peerDial(target)(ctx, "tcp", net.JoinHostPort(target.Alias, port))
	if err != nil {
		return err
	}
	return conn.Close()
}
