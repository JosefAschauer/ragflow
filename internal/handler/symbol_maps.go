package handler

import (
	"errors"
	"net/http"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"syscall"
	"unicode"
	"unicode/utf8"

	"github.com/gin-gonic/gin"

	"ragflow/internal/common"
	"ragflow/internal/forksettings/validate"
	"ragflow/internal/pyvalue"
	"ragflow/internal/server"
)

// configuredSymbolMapDirs is the fork's _configured_symbol_map_dirs
// (coverage_api.py): every non-blank RAGFLOW_SYMBOL_MAP_PATHS entry, listed
// rather than probed (R-10).
func configuredSymbolMapDirs() []string {
	var out []string
	for _, raw := range filepath.SplitList(os.Getenv("RAGFLOW_SYMBOL_MAP_PATHS")) {
		if raw = pyvalue.Strip(raw); raw != "" {
			out = append(out, purePosixPath(raw))
		}
	}
	return out
}

// purePosixPath is str(pathlib.PurePosixPath(p)): repeated separators and
// "." parts dropped, ".." kept (the kernel resolves it, possibly through a
// symlink), a leading "//" kept, a lone leading "/" kept, "" read as ".".
// filepath.Clean would fold "..", which pathlib never does.
func purePosixPath(p string) string {
	root := ""
	switch {
	case strings.HasPrefix(p, "//") && !strings.HasPrefix(p, "///"):
		root = "//"
	case strings.HasPrefix(p, "/"):
		root = "/"
	}
	var parts []string
	for _, part := range strings.Split(p, "/") {
		if part != "" && part != "." {
			parts = append(parts, part)
		}
	}
	if root == "" && len(parts) == 0 {
		return "."
	}
	return root + strings.Join(parts, "/")
}

// symbolMapDirs is the fork's _symbol_map_dirs: the built-in directories
// (builtIn: the bundled one and /config/symbol_maps), then the configured
// ones, each location once (by its resolved path when it exists). Path.exists
// (CPython 3.13) answers False for ENOENT, ENOTDIR, EBADF and ELOOP and
// raises every other stat error, before any listing (*pyOSError).
func symbolMapDirs(builtIn []string) ([]string, error) {
	dirs := append([]string(nil), builtIn...)
	dirs = append(dirs, configuredSymbolMapDirs()...)
	seen := make(map[string]struct{})
	var out []string
	for _, dir := range dirs {
		dir = purePosixPath(dir)
		key := dir
		if _, err := os.Stat(dir); err == nil {
			if abs, err := filepath.Abs(dir); err == nil {
				if resolved, err := filepath.EvalSymlinks(abs); err == nil {
					key = resolved
				}
			}
		} else {
			switch errno := errnoOf(err); errno {
			case syscall.ENOENT, syscall.ENOTDIR, syscall.EBADF, syscall.ELOOP:
			default:
				return nil, &pyOSError{errno: errno, filename: dir, err: err}
			}
		}
		if _, dup := seen[key]; !dup {
			seen[key] = struct{}{}
			out = append(out, dir)
		}
	}
	return out, nil
}

// availableSymbolMapNames is sorted(_available_symbol_maps()): the
// locations (symbolMapDirs), then their names (symbolMapNames).
func availableSymbolMapNames(builtIn []string) ([]string, error) {
	dirs, err := symbolMapDirs(builtIn)
	if err != nil {
		return nil, err
	}
	return symbolMapNames(dirs)
}

// symbolMapNames is sorted(_available_symbol_maps()) at fork fc9848db9
// (R-10): the pathlib stems of the entries matching *.json (dot files
// included, ".json" names itself), each name once. A missing built-in
// directory contributes nothing and a configured map file is skipped; any
// other listing failure (a directory that cannot be read, a configured
// location that is missing, a symlink loop, a path under a file) is the
// error, as the fork's list_symbol_map_files raises it (*pyOSError).
func symbolMapNames(dirs []string) ([]string, error) {
	configured := make(map[string]bool)
	for _, dir := range configuredSymbolMapDirs() {
		configured[dir] = true
	}
	seen := make(map[string]struct{})
	for _, dir := range dirs {
		entries, err := os.ReadDir(dir)
		if err != nil {
			errno := errnoOf(err)
			switch {
			case errno == syscall.ENOENT && !configured[dir]:
				continue
			case errno == syscall.ENOTDIR && configured[dir] && isRegularFile(dir):
				continue // a configured map file: the route lists directories only
			}
			return nil, &pyOSError{errno: errno, filename: dir, err: err}
		}
		for _, entry := range entries {
			name := entry.Name()
			if !strings.HasSuffix(name, ".json") {
				continue
			}
			if stem := strings.TrimSuffix(name, ".json"); stem != "" {
				seen[stem] = struct{}{}
			} else {
				seen[name] = struct{}{}
			}
		}
	}
	names := make([]string, 0, len(seen))
	for name := range seen {
		names = append(names, name)
	}
	sort.Strings(names)
	return names, nil
}

// isRegularFile is pathlib's is_file (the target of a symlink).
func isRegularFile(path string) bool {
	info, err := os.Stat(path)
	return err == nil && info.Mode().IsRegular()
}

func errnoOf(err error) syscall.Errno {
	var errno syscall.Errno
	if errors.As(err, &errno) {
		return errno
	}
	return 0
}

// pyOSError is the OSError os.scandir raises for a listing failure: repr
// Class(errno, 'strerror') and str "[Errno N] strerror: 'filename'", with
// CPython's errno → subclass table and glibc's strerror text. Without an
// errno it is the lab's failure, by its Go text.
type pyOSError struct {
	errno    syscall.Errno
	filename string
	err      error
}

func (e *pyOSError) Error() string { return e.str() }

func (e *pyOSError) repr() string {
	if e.errno == 0 {
		return "OSError(" + pyvalue.StrRepr(e.str()) + ")"
	}
	return osErrorClass(e.errno) + "(" + strconv.Itoa(int(e.errno)) + ", " + pyvalue.StrRepr(strerror(e.errno)) + ")"
}

func (e *pyOSError) str() string {
	if e.errno == 0 {
		return "lab failure symbol_maps: " + e.err.Error()
	}
	return "[Errno " + strconv.Itoa(int(e.errno)) + "] " + strerror(e.errno) + ": " + pyvalue.StrRepr(e.filename)
}

// strerror is glibc's text of errno: Go's table with its first letter
// capitalised.
func strerror(errno syscall.Errno) string {
	text := errno.Error()
	r, size := utf8.DecodeRuneInString(text)
	return string(unicode.ToUpper(r)) + text[size:]
}

// osErrorClass is CPython's errno → OSError subclass table (PEP 3151).
func osErrorClass(errno syscall.Errno) string {
	switch errno {
	case syscall.EAGAIN, syscall.EALREADY, syscall.EINPROGRESS:
		return "BlockingIOError"
	case syscall.EPIPE, syscall.ESHUTDOWN:
		return "BrokenPipeError"
	case syscall.ECHILD:
		return "ChildProcessError"
	case syscall.ECONNABORTED:
		return "ConnectionAbortedError"
	case syscall.ECONNREFUSED:
		return "ConnectionRefusedError"
	case syscall.ECONNRESET:
		return "ConnectionResetError"
	case syscall.EEXIST:
		return "FileExistsError"
	case syscall.ENOENT:
		return "FileNotFoundError"
	case syscall.EISDIR:
		return "IsADirectoryError"
	case syscall.ENOTDIR:
		return "NotADirectoryError"
	case syscall.EINTR:
		return "InterruptedError"
	case syscall.EACCES, syscall.EPERM:
		return "PermissionError"
	case syscall.ESRCH:
		return "ProcessLookupError"
	case syscall.ETIMEDOUT:
		return "TimeoutError"
	}
	return "OSError"
}

// ListSymbolMaps is the fork's GET /api/v1/symbol_maps (list_symbol_maps,
// coverage_api.py): the sorted names of the symbol maps the dataset settings
// can select, or the listing's exception through server_error_response.
func (h *DatasetsHandler) ListSymbolMaps(c *gin.Context) {
	var builtIn []string
	if cfg := server.GetConfig(); cfg != nil {
		builtIn = cfg.GetForkSidecarConfig().SymbolMapDirs
	}
	names, err := availableSymbolMapNames(builtIn)
	var osErr *pyOSError
	if errors.As(err, &osErr) {
		writeForkRouteError(c, validate.ServerErrorResponse(&validate.ForkError{Type: "OSError", Repr: osErr.repr(), Str: osErr.str()}))
		return
	}
	// get_json_result(data=sorted(names)): data is present even when empty.
	common.ForkJSONResult(c, http.StatusOK, common.CodeSuccess, "success", names)
}
