package labdata

import (
	"bufio"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"sync"
	"time"
)

// Entry is one request a production client sent (or refused to send).
// Client names the client (mysql, qdrant, minio); Op is the operation
// (select, session, or an HTTP method); Target is the statement, path or
// object; Refused is set when the guard stopped the request.
type Entry struct {
	At      time.Time `json:"at"`
	Client  string    `json:"client"`
	Op      string    `json:"op"`
	Target  string    `json:"target"`
	Refused string    `json:"refused,omitempty"`
}

// Ledger appends every production request to a JSON-lines file as it is
// made; CheckLedgerFile reads the file back and admits every line or fails.
type Ledger struct {
	mu   sync.Mutex
	file *os.File
	w    *bufio.Writer
}

// OpenLedger creates (truncates) the ledger file.
func OpenLedger(path string) (*Ledger, error) {
	f, err := os.OpenFile(path, os.O_CREATE|os.O_WRONLY|os.O_TRUNC, 0o600)
	if err != nil {
		return nil, err
	}
	return &Ledger{file: f, w: bufio.NewWriter(f)}, nil
}

// Record appends the entry, writes it to the file and syncs the file before
// returning, so the ledger holds every request that was attempted even when
// the process or the host dies: it is the evidence of what was sent to
// production.
func (l *Ledger) Record(e Entry) error {
	if l == nil {
		return errors.New("labdata: no ledger")
	}
	if e.At.IsZero() {
		e.At = time.Now().UTC()
	}
	data, err := json.Marshal(e)
	if err != nil {
		return err
	}
	l.mu.Lock()
	defer l.mu.Unlock()
	if _, err := l.w.Write(append(data, '\n')); err != nil {
		return err
	}
	if err := l.w.Flush(); err != nil {
		return err
	}
	return l.file.Sync()
}

// Close flushes and closes the file.
func (l *Ledger) Close() error {
	l.mu.Lock()
	defer l.mu.Unlock()
	if err := l.w.Flush(); err != nil {
		return err
	}
	return l.file.Close()
}

// ReadLedger parses a ledger file.
func ReadLedger(path string) ([]Entry, error) {
	f, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	var entries []Entry
	scanner := bufio.NewScanner(f)
	scanner.Buffer(make([]byte, 1<<20), 64<<20)
	line := 0
	for scanner.Scan() {
		line++
		if len(scanner.Bytes()) == 0 {
			continue
		}
		var e Entry
		if err := json.Unmarshal(scanner.Bytes(), &e); err != nil {
			return nil, fmt.Errorf("ledger %s line %d: %w", path, line, err)
		}
		entries = append(entries, e)
	}
	return entries, scanner.Err()
}

// AdmitProduction is the whole set of operations the export may send to
// production. Everything else, including a refused attempt, fails the run.
func AdmitProduction(e Entry) error {
	if e.Refused != "" {
		return fmt.Errorf("%s %s %q was refused: %s", e.Client, e.Op, e.Target, e.Refused)
	}
	switch e.Client {
	case "mysql":
		switch e.Op {
		case "select":
			return SelectGuard(e.Target)
		case "session":
			if e.Target != readOnlySession {
				return fmt.Errorf("mysql session statement %q is not %q", e.Target, readOnlySession)
			}
			return nil
		}
		return fmt.Errorf("mysql op %q is not admitted", e.Op)
	case "qdrant":
		return QdrantRouteGuard(e.Op, e.Target)
	case "minio":
		return MinioRouteGuard(e.Op, e.Target)
	}
	return fmt.Errorf("client %q is not admitted", e.Client)
}

// CheckLedgerFile reads a ledger file back and admits every entry.
func CheckLedgerFile(path string) (int, error) {
	entries, err := ReadLedger(path)
	if err != nil {
		return 0, err
	}
	for i, e := range entries {
		if err := AdmitProduction(e); err != nil {
			return i, fmt.Errorf("ledger %s entry %d: %w", path, i+1, err)
		}
	}
	return len(entries), nil
}
