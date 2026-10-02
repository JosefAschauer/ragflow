// golabinfra validates only the isolated four-service infrastructure stack.
// It never starts containers, reads private credentials, or changes Qdrant.
package main

import (
	"bytes"
	"crypto/rand"
	_ "embed"
	"encoding/hex"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"reflect"
	"strconv"
	"strings"
	"syscall"
	"text/template"
)

const configDir = "/home/jo/rf/config_go"
const dataDir = "/mnt/backup/ragflow-go-lab"
const networkName = "ragflow-go-lab_qdrant-go-private"

// topology is a frozen effective Compose policy. Changing it requires review;
// rendering an untrusted overlay never updates the policy automatically.
//
//go:embed topology.json
var topology []byte

func decode(data []byte) (map[string]any, error) {
	var result map[string]any
	if err := json.Unmarshal(data, &result); err != nil {
		return nil, errors.New("invalid effective Compose JSON")
	}
	return result, nil
}

func validateCompose(data []byte) (map[string]string, error) {
	actual, err := decode(data)
	if err != nil {
		return nil, err
	}
	expected, _ := decode(topology)
	services, ok := actual["services"].(map[string]any)
	if !ok || len(services) != 4 {
		return nil, errors.New("exactly four infrastructure services required")
	}
	images := map[string]string{}
	for name, policy := range expected["services"].(map[string]any) {
		service, ok := services[name].(map[string]any)
		if !ok {
			return nil, errors.New("unexpected service set")
		}
		image, ok := service["image"].(string)
		wanted := policy.(map[string]any)["image"].(string)
		if !ok || image != wanted {
			return nil, fmt.Errorf("%s requires the advisor-inspected image digest", name)
		}
		images[name] = image
		service["image"] = wanted
	}
	if !reflect.DeepEqual(actual, expected) {
		return nil, errors.New("effective Compose differs from frozen isolation/resource policy; values suppressed")
	}
	return images, nil
}

// Check every ancestor rather than only the final component. No symlinks,
// world-writable directories, special files, or unreadable empty private files.
// Only data-directory checks can acknowledge the exact shared backup ancestor.
func validatePath(path string, private, directory, acknowledgeSharedBackupMount bool) error {
	if !filepath.IsAbs(path) || filepath.Clean(path) != path {
		return errors.New("mount path must be absolute and clean")
	}
	for current := path; ; current = filepath.Dir(current) {
		info, err := os.Lstat(current)
		if err != nil {
			return fmt.Errorf("required path missing: %s", current)
		}
		if info.Mode()&os.ModeSymlink != 0 {
			return fmt.Errorf("symlink forbidden: %s", current)
		}
		if current != path && !info.IsDir() {
			return errors.New("mount ancestor is not a directory")
		}
		if current != "/tmp" && info.Mode().Perm()&0002 != 0 &&
			!(directory && !private && isAcknowledgedBackupMount(path, current, info, acknowledgeSharedBackupMount)) {
			return fmt.Errorf("world-writable path forbidden: %s", current)
		}
		if current == path {
			if directory {
				if !info.IsDir() {
					return errors.New("data mount is not a directory")
				}
			} else if !info.Mode().IsRegular() || info.Size() == 0 {
				return errors.New("required file is empty or nonregular")
			}
			if private {
				stat, ok := info.Sys().(*syscall.Stat_t)
				if !ok || int(stat.Uid) != os.Getuid() || info.Mode().Perm() != 0600 || stat.Nlink != 1 {
					return errors.New("private file requires current owner, mode 0600 and exactly one link")
				}
			}
		}
		if current == "/" {
			break
		}
	}
	return nil
}

func isAcknowledgedBackupMount(path, current string, info os.FileInfo, acknowledged bool) bool {
	stat, ok := info.Sys().(*syscall.Stat_t)
	return acknowledged && current == "/mnt/backup" &&
		strings.HasPrefix(path, dataDir+"/") && filepath.Clean(path) == path &&
		info.IsDir() && info.Mode()&os.ModeSymlink == 0 &&
		info.Mode().Perm() == 0777 && ok && stat.Uid == 0
}

func checkPrivateDir(info os.FileInfo, uid int) error {
	stat, ok := info.Sys().(*syscall.Stat_t)
	if !info.IsDir() || !ok || int(stat.Uid) != uid || info.Mode().Perm() != 0700 {
		return errors.New("secret directory requires current owner and mode 0700")
	}
	return nil
}

func validatePrivateDir(path string) error {
	if err := validatePath(path, false, true, false); err != nil {
		return err
	}
	info, err := os.Lstat(path)
	if err != nil {
		return err
	}
	return checkPrivateDir(info, os.Getuid())
}

func checkBudget(dataFree, rootFree, availableRAM uint64, separate bool) error {
	const gib = uint64(1 << 30)
	// Eight GiB infrastructure + existing four GiB Qdrant; leave eight GiB
	// available for the host. Memory-swap equals memory on each service.
	if !separate || dataFree < 100*gib || rootFree < 30*gib || availableRAM < 16*gib {
		return errors.New("budget requires separate data filesystem, 100 GiB data/30 GiB root reserves and 16 GiB available RAM")
	}
	return nil
}

func validateHost(acknowledgeSharedBackupMount bool) error {
	for _, name := range []string{"mysql", "minio", "nats", "kvrocks"} {
		if err := validatePath(filepath.Join(dataDir, name), false, true, acknowledgeSharedBackupMount); err != nil {
			return err
		}
		if syscall.Access(filepath.Join(dataDir, name), 2) != nil {
			return errors.New("data directory not writable by current user")
		}
	}
	for _, name := range []string{"mysql-password", "mysql-root-password", "minio-user", "minio-password", "kvrocks-password", "kvrocks-go.conf"} {
		if err := validatePath(configDir+"/secrets/infra/"+name, true, false, false); err != nil {
			return err
		}
	}
	for _, name := range []string{"service_conf.go-lab.yaml", "images.go-stack.env"} {
		if err := validatePath(configDir+"/"+name, true, false, false); err != nil {
			return err
		}
	}
	if err := validatePath(configDir+"/nats-go.conf", false, false, false); err != nil {
		return err
	}
	for _, path := range []string{configDir + "/secrets", configDir + "/secrets/infra"} {
		if err := validatePrivateDir(path); err != nil {
			return err
		}
	}
	var dataFS, rootFS syscall.Statfs_t
	if err := syscall.Statfs(dataDir, &dataFS); err != nil {
		return err
	}
	if err := syscall.Statfs("/", &rootFS); err != nil {
		return err
	}
	dataInfo, _ := os.Stat(dataDir)
	rootInfo, _ := os.Stat("/")
	for _, name := range []string{"mysql", "minio", "nats", "kvrocks"} {
		info, err := os.Stat(filepath.Join(dataDir, name))
		if err != nil || info.Sys().(*syscall.Stat_t).Dev != dataInfo.Sys().(*syscall.Stat_t).Dev {
			return errors.New("data child must be on the approved backup filesystem")
		}
	}
	mem, err := os.ReadFile("/proc/meminfo")
	if err != nil {
		return err
	}
	var available uint64
	for _, line := range strings.Split(string(mem), "\n") {
		fields := strings.Fields(line)
		if len(fields) == 3 && fields[0] == "MemAvailable:" {
			n, _ := strconv.ParseUint(fields[1], 10, 64)
			available = n * 1024
		}
	}
	if dataFS.Flags&1 != 0 {
		return errors.New("data filesystem is read-only")
	}
	return checkBudget(dataFS.Bavail*uint64(dataFS.Bsize), rootFS.Bavail*uint64(rootFS.Bsize), available, dataInfo.Sys().(*syscall.Stat_t).Dev != rootInfo.Sys().(*syscall.Stat_t).Dev)
}

func dockerOutput(args ...string) ([]byte, error) {
	// Never echo Docker stderr: image/daemon failures are reported generically.
	out, err := exec.Command("docker", args...).Output()
	if err != nil {
		return nil, errors.New("read-only Docker inspection failed; no pull or mutation attempted")
	}
	return out, nil
}

func validateDocker(images map[string]string) error {
	for _, image := range images {
		if _, err := dockerOutput("image", "inspect", image, "--format", "{{.Id}}"); err != nil {
			return errors.New("required pinned image unavailable locally or Docker access denied")
		}
	}
	out, err := dockerOutput("network", "inspect", networkName)
	if err != nil {
		return err
	}
	var networks []struct {
		Name       string
		Driver     string
		Internal   bool
		Containers map[string]struct{ Name string }
	}
	if json.Unmarshal(out, &networks) != nil || len(networks) != 1 || networks[0].Name != networkName || networks[0].Driver != "bridge" || !networks[0].Internal {
		return errors.New("external Qdrant network must be the existing internal bridge")
	}
	for _, c := range networks[0].Containers {
		if c.Name == "qdrant-go" {
			continue
		}
		allowed := false
		for name := range images {
			if c.Name == "ragflow-go-stack-"+name+"-1" {
				allowed = true
			}
		}
		if !allowed {
			return errors.New("unexpected container attached to lab network")
		}
	}
	return nil
}

// This file contains image references only, never credential values. Match the
// effective images to it so inherited GOLAB_* variables cannot silently win.
func validateImagePins(data []byte, images map[string]string) error {
	keys := map[string]string{"GOLAB_MYSQL_IMAGE": "mysql-go", "GOLAB_MINIO_IMAGE": "minio-go", "GOLAB_NATS_IMAGE": "nats-go", "GOLAB_KVROCKS_IMAGE": "kvrocks-go"}
	seen := map[string]bool{}
	for _, line := range strings.Split(string(data), "\n") {
		line = strings.TrimSpace(line)
		if line == "" || strings.HasPrefix(line, "#") {
			continue
		}
		key, value, ok := strings.Cut(line, "=")
		service, known := keys[key]
		if !ok || !known || seen[key] || images[service] != value {
			return errors.New("image pin file differs from effective images or contains unexpected fields; values suppressed")
		}
		seen[key] = true
	}
	if len(seen) != 4 {
		return errors.New("image pin file must contain exactly four pins")
	}
	return nil
}

// generatePrivate is invoked only by the main advisor after review. It creates
// fresh infrastructure secrets, never reads or copies model credential files, and
// refuses to replace existing output. Partial outputs require explicit review.
func generatePrivate(repo, destDir string) error {
	if err := validatePath(destDir, false, true, false); err != nil {
		return err
	}
	secrets := destDir + "/secrets/infra"
	if _, err := os.Lstat(secrets); !os.IsNotExist(err) {
		return errors.New("infra secret directory already exists or cannot be inspected; refusing overwrite")
	}
	files := []string{"service_conf.go-lab.yaml", "nats-go.conf"}
	for _, name := range files {
		if _, err := os.Lstat(destDir + "/" + name); !os.IsNotExist(err) {
			return errors.New("generated config already exists or cannot be inspected")
		}
	}
	// Parse all nonsecret templates before writing any private output.
	templates := map[string]*template.Template{}
	for _, name := range []string{"service_conf.go-lab.yaml", "kvrocks-go.conf"} {
		source, err := os.ReadFile(filepath.Join(repo, "docker/config_go", name+".tmpl"))
		if err != nil {
			return err
		}
		t, err := template.New(name).Option("missingkey=error").Parse(string(source))
		if err != nil {
			return err
		}
		templates[name] = t
	}
	nats, err := os.ReadFile(filepath.Join(repo, "docker/config_go/nats-go.conf"))
	if err != nil {
		return err
	}
	values := map[string]string{}
	names := map[string]string{"MySQLPassword": "mysql-password", "MySQLRootPassword": "mysql-root-password", "MinioUser": "minio-user", "MinioPassword": "minio-password", "KvrocksPassword": "kvrocks-password", "ClickhousePassword": "clickhouse-password"}
	for key := range names {
		size := 24
		if key == "MinioUser" {
			size = 10
		}
		value := make([]byte, size)
		if _, err := rand.Read(value); err != nil {
			return err
		}
		values[key] = hex.EncodeToString(value)
	}
	// Execute every template before creating directories or output files.
	// Template errors can include values, so do not expose execution details.
	rendered := map[string][]byte{}
	for name, t := range templates {
		var buf bytes.Buffer
		if err := t.Execute(&buf, values); err != nil {
			return errors.New("private config template rendering failed; no output created")
		}
		rendered[name] = buf.Bytes()
	}
	parent := destDir + "/secrets"
	if _, err := os.Lstat(parent); os.IsNotExist(err) {
		if err := os.Mkdir(parent, 0700); err != nil {
			return err
		}
		if err := syncDir(destDir); err != nil {
			return err
		}
	} else if err != nil {
		return err
	}
	if err := validatePrivateDir(parent); err != nil {
		return err
	}
	if err := os.Mkdir(secrets, 0700); err != nil {
		return err
	}
	if err := validatePrivateDir(secrets); err != nil {
		return err
	}
	if err := syncDir(parent); err != nil {
		return err
	}
	for key, name := range names {
		if err := writeExclusive(secrets+"/"+name, []byte(values[key]+"\n")); err != nil {
			return err
		}
	}
	for name, data := range rendered {
		dest := destDir + "/" + name
		if name == "kvrocks-go.conf" {
			dest = secrets + "/" + name
		}
		if err := writeExclusive(dest, data); err != nil {
			return err
		}
	}
	return writeExclusive(destDir+"/nats-go.conf", nats)
}

func writeExclusive(path string, data []byte) error {
	file, err := os.OpenFile(path, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600)
	if err != nil {
		return errors.New("private output exists or cannot be created")
	}
	_, err = file.Write(data)
	if err == nil {
		err = file.Sync()
	}
	closeErr := file.Close()
	if err != nil {
		return err
	}
	if closeErr != nil {
		return closeErr
	}
	return syncDir(filepath.Dir(path))
}

func syncDir(path string) error {
	dir, err := os.Open(path)
	if err != nil {
		return err
	}
	syncErr := dir.Sync()
	closeErr := dir.Close()
	if syncErr != nil {
		return syncErr
	}
	return closeErr
}

func run(args []string) error {
	if len(args) > 0 && args[0] == "generate-private" {
		if len(args) != 2 {
			return errors.New("usage: golabinfra generate-private REPO")
		}
		if err := generatePrivate(args[1], configDir); err != nil {
			return err
		}
		fmt.Println("Fresh private infrastructure configs created; application remains disabled")
		return nil
	}
	flags := flag.NewFlagSet("golabinfra", flag.ContinueOnError)
	input := flags.String("compose-json", "", "effective standalone Compose JSON")
	configOnly := flags.Bool("config-only", false, "topology only; no host or Docker checks")
	acknowledgeSharedBackupMount := flags.Bool("acknowledge-shared-backup-mount", false, "accept root-owned real /mnt/backup mode 0777 for lab data ancestors only")
	if err := flags.Parse(args); err != nil {
		return err
	}
	if *input == "" || flags.NArg() != 0 {
		return errors.New("--compose-json required")
	}
	data, err := os.ReadFile(*input)
	if err != nil {
		return errors.New("cannot read effective Compose JSON")
	}
	images, err := validateCompose(data)
	if err != nil {
		return err
	}
	if *acknowledgeSharedBackupMount {
		fmt.Fprintln(os.Stderr, "WARNING: acknowledging shared root-owned /mnt/backup mode 0777; local users can rename or replace lab data directories. Child paths and private paths remain strict; mount permissions are unchanged.")
	}
	if *configOnly {
		fmt.Println("CONFIG PASS: topology only; host, images, private files and runtime remain unchecked")
		return nil
	}
	if err := validateHost(*acknowledgeSharedBackupMount); err != nil {
		return err
	}
	pins, err := os.ReadFile(configDir + "/images.go-stack.env")
	if err != nil {
		return errors.New("cannot read nonsecret image pin file")
	}
	if err := validateImagePins(pins, images); err != nil {
		return err
	}
	if err := validateDocker(images); err != nil {
		return err
	}
	fmt.Println("PREFLIGHT PASS: topology, private-file metadata, storage reserves, RAM, local images and internal network; runtime readiness remains pending")
	return nil
}

func main() {
	if err := run(os.Args[1:]); err != nil {
		fmt.Fprintln(os.Stderr, "FAIL:", err)
		os.Exit(1)
	}
}
