package labdata

import (
	"context"
	"database/sql"
	"errors"
	"fmt"
	"os"
	"regexp"
	"strings"

	"github.com/go-sql-driver/mysql"
)

// Row is one result row: column name to value, nil for SQL NULL. Every value
// is the server's text form (the driver's text protocol), including JSON and
// datetime columns, so nothing is reinterpreted before the column maps.
type Row map[string]*string

// ProdMySQL is the one production MySQL route: a single TCP connection whose
// session is READ ONLY and whose statements pass SelectGuard. Every statement
// is recorded on the ledger before it is sent.
type ProdMySQL struct {
	db     *sql.DB
	conn   *sql.Conn
	ledger *Ledger
}

// OpenProdMySQL connects to addr (host:port) as user with the password read
// from passwordFile (never logged), selects database, and makes the session
// read-only. The password is held only inside the driver configuration.
func OpenProdMySQL(ctx context.Context, addr, user, passwordFile, database string, ledger *Ledger) (*ProdMySQL, error) {
	password, err := readSecretFile(passwordFile)
	if err != nil {
		return nil, err
	}
	connector, err := mysql.NewConnector(prodMySQLConfig(addr, user, password, database))
	if err != nil {
		return nil, err
	}
	db := sql.OpenDB(connector)
	db.SetMaxOpenConns(1)
	conn, err := db.Conn(ctx)
	if err != nil {
		db.Close()
		return nil, fmt.Errorf("production mysql: %w", err)
	}
	p := &ProdMySQL{db: db, conn: conn, ledger: ledger}
	if err := ledger.Record(Entry{Client: "mysql", Op: "session", Target: readOnlySession}); err != nil {
		p.Close()
		return nil, err
	}
	if _, err := conn.ExecContext(ctx, readOnlySession); err != nil {
		p.Close()
		return nil, fmt.Errorf("production mysql: read-only session: %w", err)
	}
	rows, err := p.Select(ctx, sessionCheck)
	if err != nil {
		p.Close()
		return nil, err
	}
	if len(rows) != 1 || rows[0].Val("ro") != "1" {
		p.Close()
		return nil, errors.New("production mysql: the session is not read-only")
	}
	for _, name := range []string{"client", "connection", "results"} {
		if got := rows[0].Val("cs_" + name); got != "utf8mb4" {
			p.Close()
			return nil, fmt.Errorf("production mysql: character_set_%s is %q, not utf8mb4", name, got)
		}
	}
	return p, nil
}

// sessionCheck reads the session state the export relies on: read-only, and
// utf8mb4 on the wire as negotiated in the handshake.
const sessionCheck = "SELECT @@session.transaction_read_only AS ro, @@session.character_set_client AS cs_client, " +
	"@@session.character_set_connection AS cs_connection, @@session.character_set_results AS cs_results"

// prodMySQLConfig is the driver configuration. go-sql-driver v1.7.0 sends no
// statement of its own on connect with it: the collation (utf8mb4_general_ci,
// NewConfig's default) travels in the handshake packet, Params is empty so
// handleParams runs no SET (a charset param would send SET NAMES), and
// MaxAllowedPacket is set so the driver does not query max_allowed_packet.
func prodMySQLConfig(addr, user, password, database string) *mysql.Config {
	cfg := mysql.NewConfig()
	cfg.User, cfg.Passwd, cfg.Net, cfg.Addr, cfg.DBName = user, password, "tcp", addr, database
	cfg.ParseTime = false
	return cfg
}

// Close releases the connection.
func (p *ProdMySQL) Close() error {
	if p.conn != nil {
		_ = p.conn.Close()
	}
	return p.db.Close()
}

// Select runs one guarded SELECT and returns its rows.
func (p *ProdMySQL) Select(ctx context.Context, stmt string) ([]Row, error) {
	if err := SelectGuard(stmt); err != nil {
		_ = p.ledger.Record(Entry{Client: "mysql", Op: "select", Target: stmt, Refused: err.Error()})
		return nil, fmt.Errorf("labdata: production guard: %w", err)
	}
	if err := p.ledger.Record(Entry{Client: "mysql", Op: "select", Target: stmt}); err != nil {
		return nil, err
	}
	rows, err := p.conn.QueryContext(ctx, stmt)
	if err != nil {
		return nil, fmt.Errorf("production mysql: %w", err)
	}
	defer rows.Close()
	return scanRows(rows)
}

func scanRows(rows *sql.Rows) ([]Row, error) {
	columns, err := rows.Columns()
	if err != nil {
		return nil, err
	}
	var out []Row
	for rows.Next() {
		raw := make([]sql.RawBytes, len(columns))
		dest := make([]any, len(columns))
		for i := range raw {
			dest[i] = &raw[i]
		}
		if err := rows.Scan(dest...); err != nil {
			return nil, err
		}
		row := make(Row, len(columns))
		for i, name := range columns {
			if raw[i] == nil {
				row[name] = nil
				continue
			}
			value := string(raw[i])
			row[name] = &value
		}
		out = append(out, row)
	}
	return out, rows.Err()
}

var hexID = regexp.MustCompile(`^[0-9a-f]{32}$`)

// sqlIDList renders ids as a quoted IN-list; every id must be a 32-hex id,
// so no quoting beyond the literal quotes is needed.
func sqlIDList(ids []string) (string, error) {
	if len(ids) == 0 {
		return "", fmt.Errorf("empty id list")
	}
	quoted := make([]string, len(ids))
	for i, id := range ids {
		if !hexID.MatchString(id) {
			return "", fmt.Errorf("id %q is not a 32-hex id", id)
		}
		quoted[i] = "'" + id + "'"
	}
	return "(" + strings.Join(quoted, ",") + ")", nil
}

// sqlString quotes a literal; backslashes and quotes are doubled.
func sqlString(s string) string {
	return "'" + strings.NewReplacer(`\`, `\\`, `'`, `''`).Replace(s) + "'"
}

func readSecretFile(path string) (string, error) {
	if path == "" {
		return "", fmt.Errorf("secret file path is empty")
	}
	data, err := os.ReadFile(path)
	if err != nil {
		return "", fmt.Errorf("read secret file: %w", err)
	}
	return strings.TrimRight(string(data), "\r\n"), nil
}

// Val returns the column's text or "" for NULL.
func (r Row) Val(column string) string {
	if v := r[column]; v != nil {
		return *v
	}
	return ""
}
