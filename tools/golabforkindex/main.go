// Command golabforkindex serves the fork-index gateway for one lab attempt.
//
//	golabforkindex -config attempt.json            serve until SIGTERM
//	golabforkindex -config attempt.json -migrate   create the two upstream tables it writes
//
// SIGUSR2 compensates the attempt (deletes its points, restores the task
// checkpoint) and exits 3. The config holds no secrets: the MySQL password is
// read from the named file.
package main

import (
	"context"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"log"
	"net/http"
	"os"
	"os/signal"
	"path/filepath"
	"strings"
	"sync/atomic"
	"syscall"
	"time"

	"ragflow/internal/dao"
	"ragflow/internal/engine/kvrocks"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkindex"
	"ragflow/internal/ingestion/forkrun"

	"gorm.io/driver/mysql"
	"gorm.io/gorm"
	"gorm.io/gorm/logger"
)

type config struct {
	// JournalDir, when set, receives each forwarded mutation as a numbered file.
	JournalDir string            `json:"journal_dir,omitempty"`
	Listen     string            `json:"listen"`
	Kvrocks    kvrocksConfig     `json:"kvrocks"`
	QdrantURL  string            `json:"qdrant_url"`
	MySQL      mysqlConfig       `json:"mysql"`
	Attempt    forkindex.Attempt `json:"attempt"`
}

type kvrocksConfig struct {
	Addr, PasswordFile string
}

type mysqlConfig struct {
	Host, User, Database, PasswordFile string
	Port                               int
}

func main() {
	configPath := flag.String("config", "", "attempt configuration JSON")
	migrate := flag.Bool("migrate", false, "create system_settings and task tables, then exit")
	flag.Parse()
	raw, err := os.ReadFile(*configPath)
	if err != nil {
		log.Fatal("read config: ", err)
	}
	var cfg config
	decoder := json.NewDecoder(strings.NewReader(string(raw)))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(&cfg); err != nil {
		log.Fatal("parse config: ", err)
	}
	password, err := os.ReadFile(cfg.MySQL.PasswordFile)
	if err != nil {
		log.Fatal("read MySQL password file: ", err)
	}
	dsn := fmt.Sprintf("%s:%s@tcp(%s:%d)/%s?charset=utf8mb4&parseTime=True&loc=Local&clientFoundRows=true", cfg.MySQL.User,
		strings.TrimSpace(string(password)), cfg.MySQL.Host, cfg.MySQL.Port, cfg.MySQL.Database)
	db, err := gorm.Open(mysql.Open(dsn), &gorm.Config{Logger: logger.Default.LogMode(logger.Silent)})
	if err != nil {
		log.Fatal("open MySQL: ", err)
	}
	if *migrate {
		if err := db.AutoMigrate(&entity.SystemSettings{}, &entity.Task{}); err != nil {
			log.Fatal("migrate: ", err)
		}
		log.Print("created system_settings and task tables")
		return
	}
	gateway, err := forkindex.New(cfg.Attempt, cfg.QdrantURL, &http.Client{Timeout: 120 * time.Second},
		forkindex.SQLStateStore{DB: db, DAO: dao.NewSystemSettingsDAO()},
		forkindex.SQLTaskCheckpoint{DB: db, DAO: dao.NewTaskDAO()},
		func(context.Context, string, string) error { return fmt.Errorf("object store not configured") },
		func() bool { return false })
	if err != nil {
		log.Fatal(err)
	}
	// One attempt per collection at a time (plan G1): the fork's create and
	// readiness steps act on the shared tenant collection.
	held, release, err := lockCollection(cfg)
	if err != nil {
		log.Fatal(err)
	}
	if err := requireFreshDocument(cfg, db); err != nil {
		release()
		log.Fatal(err)
	}
	if cfg.JournalDir != "" {
		var sequence atomic.Int64
		gateway.OnForward = func(method, path, query string, body []byte, status int) {
			n := sequence.Add(1)
			record, _ := json.Marshal(map[string]any{"method": method, "path": path, "query": query, "status": status,
				"body": json.RawMessage(body)})
			if err := os.WriteFile(filepath.Join(cfg.JournalDir, fmt.Sprintf("%04d.json", n)), record, 0o640); err != nil {
				log.Print("journal write failed: ", err)
			}
		}
	}
	server := &http.Server{Addr: cfg.Listen, Handler: gateway, ReadHeaderTimeout: 10 * time.Second}
	go func() {
		if err := server.ListenAndServe(); err != nil && err != http.ErrServerClosed {
			log.Fatal(err)
		}
	}()
	log.Printf("fork-index gateway for %s/%s on %s", cfg.Attempt.KBID, cfg.Attempt.DocID, cfg.Listen)
	signals := make(chan os.Signal, 1)
	signal.Notify(signals, syscall.SIGTERM, syscall.SIGINT, syscall.SIGUSR2)
	compensate := false
	select {
	case sig := <-signals:
		compensate = sig == syscall.SIGUSR2
	case <-held.Done():
		log.Print("collection lock lost; stopping and compensating the attempt")
		compensate = true
	}
	// Stop refuses new mutations and waits for admitted ones (bounded by the
	// 120 s Qdrant client timeout), so compensation sees every write.
	stopCtx, cancelStop := context.WithTimeout(context.Background(), 150*time.Second)
	stopErr := gateway.Stop(stopCtx)
	_ = server.Shutdown(stopCtx)
	cancelStop()
	if stopErr != nil {
		release()
		log.Print("cannot stop the attempt safely: ", stopErr)
		os.Exit(4)
	}
	if compensate {
		compensateCtx, cancelCompensate := context.WithTimeout(context.Background(), 120*time.Second)
		err := gateway.Compensate(compensateCtx)
		cancelCompensate()
		release()
		if err != nil {
			log.Print("compensation failed: ", err)
			os.Exit(4)
		}
		log.Printf("compensated")
		os.Exit(3)
	}
	release()
	log.Printf("upserted %d points", len(gateway.Upserted()))
}

const (
	collectionLockTTL   = 5 * time.Minute
	collectionLockRenew = time.Minute
)

// lockCollection takes the tenant collection's index lock exclusive (rebase
// invariant L26: every slot, whatever slot count the ingestor runs with) and
// renews it while the gateway runs. A failed renewal is retried until the
// lease could have expired; only then is the returned context cancelled.
func lockCollection(cfg config) (context.Context, func(), error) {
	password, err := os.ReadFile(cfg.Kvrocks.PasswordFile)
	if err != nil {
		return nil, nil, fmt.Errorf("read Kvrocks password file: %w", err)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()
	client, err := kvrocks.NewClient(ctx, cfg.Kvrocks.Addr, strings.TrimSpace(string(password)), 0)
	if err != nil {
		return nil, nil, err
	}
	lock := forkrun.SlotLock{Key: forkrun.IndexLockKey(cfg.Attempt.Collection),
		Locks: func(key string, wait time.Duration) forkrun.Lock {
			return client.NewLock(key, "", collectionLockTTL, wait)
		},
		Wait: 30 * time.Second, TTL: collectionLockTTL, RenewEvery: collectionLockRenew}
	held, release, err := lock.Exclusive(context.Background())
	if errors.Is(err, forkrun.ErrLeaseUnavailable) {
		return nil, nil, fmt.Errorf("collection %s is held by another attempt", cfg.Attempt.Collection)
	}
	if err != nil {
		return nil, nil, fmt.Errorf("collection lock: %w", err)
	}
	return held, release, nil
}

// requireFreshDocument admits only a fresh document: no points in the
// collection and an empty task checkpoint (this gate's scope; reruns wait for
// Gate D generation fencing). The document's chunk/token/duration counters
// live in the document table, which the lab does not have yet; Gate D checks
// them when documents are dispatched.
func requireFreshDocument(cfg config, db *gorm.DB) error {
	var task entity.Task
	if err := db.First(&task, "id = ?", cfg.Attempt.TaskID).Error; err != nil {
		return fmt.Errorf("attempt task: %w", err)
	}
	if task.ChunkIDs != nil && *task.ChunkIDs != "" {
		return fmt.Errorf("task %s already has a chunk checkpoint", task.ID)
	}
	body, _ := json.Marshal(map[string]any{"exact": true, "filter": map[string]any{"must": []any{
		map[string]any{"key": "doc_id", "match": map[string]any{"value": cfg.Attempt.DocID}},
		map[string]any{"key": "kb_id", "match": map[string]any{"value": cfg.Attempt.KBID}},
	}}})
	url := strings.TrimRight(cfg.QdrantURL, "/") + "/collections/" + cfg.Attempt.Collection + "/points/count"
	resp, err := http.Post(url, "application/json", strings.NewReader(string(body)))
	if err != nil {
		return fmt.Errorf("freshness check: %w", err)
	}
	defer resp.Body.Close()
	if resp.StatusCode == http.StatusNotFound {
		return nil // no collection yet
	}
	var result struct {
		Result struct {
			Count int `json:"count"`
		} `json:"result"`
	}
	if resp.StatusCode != http.StatusOK || json.NewDecoder(resp.Body).Decode(&result) != nil {
		return fmt.Errorf("freshness check: status %d", resp.StatusCode)
	}
	if result.Result.Count != 0 {
		return fmt.Errorf("document %s already has %d points; reruns need Gate D fencing", cfg.Attempt.DocID, result.Result.Count)
	}
	return nil
}
