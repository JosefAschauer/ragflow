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
//
// Record writes each entry to the file (write(2), past every user-space
// buffer) before it returns, and the request is sent only after that, so a
// process that dies at any point leaves every attempted request in the file.
// Durability against a host or kernel crash is batched: the file is synced
// once syncEvery entries are unsynced, at most syncAfter after an unsynced
// entry was written, on Sync (the exporter calls it at every phase end) and on
// Close. A host crash can therefore lose at most the last syncEvery entries
// or syncAfter of them. Syncing every entry cost one fsync (~55 ms on the
// backup HDD, 2026-10-09) per production request, which was most of the
// export's object phase.
type Ledger struct {
	mu       sync.Mutex
	file     *os.File
	w        *bufio.Writer
	unsynced int
	timer    *time.Timer
	// err is the first failed sync; every later Record, Sync and Close
	// returns it, so no request is sent after durability failed.
	err       error
	closed    bool
	syncEvery int
	syncAfter time.Duration
	// syncFile syncs the file (a test counts the calls).
	syncFile func() error
}

// Ledger durability batching (see Ledger).
const (
	ledgerSyncEvery = 256
	ledgerSyncAfter = time.Second
)

// OpenLedger creates (truncates) the ledger file.
func OpenLedger(path string) (*Ledger, error) {
	f, err := os.OpenFile(path, os.O_CREATE|os.O_WRONLY|os.O_TRUNC, 0o600)
	if err != nil {
		return nil, err
	}
	return &Ledger{file: f, w: bufio.NewWriter(f), syncEvery: ledgerSyncEvery, syncAfter: ledgerSyncAfter, syncFile: f.Sync}, nil
}

// Record appends the entry and writes it to the file before returning; the
// file is synced as the Ledger comment describes.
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
	if l.err != nil {
		return l.err
	}
	if l.closed {
		return errors.New("labdata: ledger closed")
	}
	if _, err := l.w.Write(append(data, '\n')); err != nil {
		return err
	}
	if err := l.w.Flush(); err != nil {
		return err
	}
	l.unsynced++
	if l.unsynced >= l.syncEvery {
		return l.syncLocked()
	}
	if l.timer == nil {
		l.timer = time.AfterFunc(l.syncAfter, l.deferredSync)
	}
	return nil
}

// deferredSync is the syncAfter timer: it syncs entries no later Record
// synced.
func (l *Ledger) deferredSync() {
	l.mu.Lock()
	defer l.mu.Unlock()
	l.timer = nil
	if l.err == nil && !l.closed {
		_ = l.syncLocked()
	}
}

// syncLocked syncs the unsynced entries; l.mu is held.
func (l *Ledger) syncLocked() error {
	if l.timer != nil {
		l.timer.Stop()
		l.timer = nil
	}
	if l.unsynced == 0 {
		return nil
	}
	if err := l.syncFile(); err != nil {
		l.err = fmt.Errorf("labdata: ledger sync: %w", err)
		return l.err
	}
	l.unsynced = 0
	return nil
}

// Sync makes every recorded entry durable.
func (l *Ledger) Sync() error {
	l.mu.Lock()
	defer l.mu.Unlock()
	if l.err != nil {
		return l.err
	}
	return l.syncLocked()
}

// Close flushes, syncs and closes the file; closing twice is a no-op.
func (l *Ledger) Close() error {
	l.mu.Lock()
	defer l.mu.Unlock()
	if l.closed {
		return l.err
	}
	l.closed = true
	if err := l.w.Flush(); err != nil {
		l.file.Close()
		return err
	}
	if l.err == nil {
		_ = l.syncLocked()
	}
	if l.timer != nil {
		l.timer.Stop()
		l.timer = nil
	}
	if err := l.file.Close(); err != nil && l.err == nil {
		return err
	}
	return l.err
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
