package main

import (
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"syscall"
)

const (
	labProject        = "ragflow-go-lab"
	labImage          = "qdrant/qdrant@sha256:057ee3a8da769fe7310dd3537b4dc7583bf87a95ce8ac43c0af5a46bc580d1fc"
	labConfig         = "/home/jo/rf/config_go/qdrant-go.yaml"
	labLink           = "/home/jo/rf/qdrant_go_data"
	labData           = "/mnt/backup/ragflow-go-lab/qdrant"
	linuxReadOnlyFlag = 1
	linuxWriteAccess  = 2
)

type composeModel struct {
	Name     string                    `json:"name"`
	Services map[string]composeService `json:"services"`
	Networks map[string]composeNetwork `json:"networks"`
}

type composeService struct {
	Image        string          `json:"image"`
	Container    string          `json:"container_name"`
	Restart      string          `json:"restart"`
	Expose       []string        `json:"expose"`
	Ports        []any           `json:"ports"`
	NetworkMode  string          `json:"network_mode"`
	PIDMode      string          `json:"pid"`
	IPCMode      string          `json:"ipc"`
	User         string          `json:"user"`
	Command      any             `json:"command"`
	Entrypoint   any             `json:"entrypoint"`
	VolumesFrom  []string        `json:"volumes_from"`
	Networks     json.RawMessage `json:"networks"`
	Volumes      []composeMount  `json:"volumes"`
	Privileged   bool            `json:"privileged"`
	CapAdd       []string        `json:"cap_add"`
	Devices      []any           `json:"devices"`
	Environment  map[string]any  `json:"environment"`
	EnvFile      []string        `json:"env_file"`
	Secrets      []any           `json:"secrets"`
	ExtraHosts   []any           `json:"extra_hosts"`
	MemLimit     any             `json:"mem_limit"`
	MemswapLimit any             `json:"memswap_limit"`
	CPUs         float64         `json:"cpus"`
	PidsLimit    int             `json:"pids_limit"`
	Logging      struct {
		Driver  string            `json:"driver"`
		Options map[string]string `json:"options"`
	} `json:"logging"`
	Blkio struct {
		Read  []deviceRate `json:"device_read_bps"`
		Write []deviceRate `json:"device_write_bps"`
	} `json:"blkio_config"`
}

type deviceRate struct {
	Path string `json:"Path"`
	Rate string `json:"Rate"`
}

type composeMount struct {
	Type     string `json:"type"`
	Source   string `json:"source"`
	Target   string `json:"target"`
	ReadOnly bool   `json:"read_only"`
	Bind     struct {
		CreateHostPath *bool `json:"create_host_path"`
	} `json:"bind"`
}

type composeNetwork struct {
	Name     string `json:"name"`
	Driver   string `json:"driver"`
	Internal bool   `json:"internal"`
}

func onlyKeys(raw json.RawMessage, allowed ...string) (map[string]json.RawMessage, error) {
	var object map[string]json.RawMessage
	if err := json.Unmarshal(raw, &object); err != nil || object == nil {
		return nil, errors.New("effective Compose field must be an object")
	}
	for key := range object {
		found := false
		for _, candidate := range allowed {
			if key == candidate {
				found = true
				break
			}
		}
		if !found {
			return nil, fmt.Errorf("unexpected effective Compose field %q", key)
		}
	}
	return object, nil
}

func validateComposeKeys(data []byte) error {
	top, err := onlyKeys(data, "name", "services", "networks")
	if err != nil {
		return err
	}
	services, err := onlyKeys(top["services"], "qdrant-go")
	if err != nil {
		return err
	}
	service, err := onlyKeys(services["qdrant-go"], "blkio_config", "cpus", "command", "container_name", "entrypoint", "expose", "image", "logging", "mem_limit", "memswap_limit", "networks", "pids_limit", "restart", "volumes")
	if err != nil {
		return err
	}
	serviceNetworks, err := onlyKeys(service["networks"], "qdrant-go-private")
	if err != nil {
		return err
	}
	if strings.TrimSpace(string(serviceNetworks["qdrant-go-private"])) != "null" {
		return errors.New("unexpected service network options")
	}
	networks, err := onlyKeys(top["networks"], "qdrant-go-private")
	if err != nil {
		return err
	}
	network, err := onlyKeys(networks["qdrant-go-private"], "name", "driver", "internal", "ipam")
	if err != nil {
		return err
	}
	if _, ok := network["ipam"]; ok {
		if ipam, err := onlyKeys(network["ipam"]); err != nil || len(ipam) != 0 {
			return errors.New("unexpected network IPAM settings")
		}
	}
	logging, err := onlyKeys(service["logging"], "driver", "options")
	if err != nil {
		return err
	}
	if _, err := onlyKeys(logging["options"], "max-size", "max-file"); err != nil {
		return err
	}
	blkio, err := onlyKeys(service["blkio_config"], "device_read_bps", "device_write_bps")
	if err != nil {
		return err
	}
	for _, direction := range []string{"device_read_bps", "device_write_bps"} {
		var rates []json.RawMessage
		if err := json.Unmarshal(blkio[direction], &rates); err != nil || len(rates) != 1 {
			return errors.New("unexpected block I/O rate set")
		}
		if _, err := onlyKeys(rates[0], "Path", "Rate"); err != nil {
			return err
		}
	}
	var mounts []json.RawMessage
	if err := json.Unmarshal(service["volumes"], &mounts); err != nil || len(mounts) != 2 {
		return errors.New("unexpected mount set")
	}
	for _, mount := range mounts {
		fields, err := onlyKeys(mount, "type", "source", "target", "read_only", "bind")
		if err != nil {
			return err
		}
		if _, err := onlyKeys(fields["bind"], "create_host_path"); err != nil {
			return err
		}
	}
	return nil
}

func validateCompose(data []byte) error {
	if err := validateComposeKeys(data); err != nil {
		return err
	}
	var model composeModel
	if err := json.Unmarshal(data, &model); err != nil {
		return fmt.Errorf("effective Compose JSON: %w", err)
	}
	if model.Name != labProject || len(model.Services) != 1 || len(model.Networks) != 1 {
		return errors.New("unexpected project, service, or network set")
	}
	service, ok := model.Services["qdrant-go"]
	if !ok || service.Image != labImage || service.Container != "qdrant-go" || service.Restart != "no" {
		return errors.New("unexpected image, container target, or restart policy")
	}
	if len(service.Expose) != 2 || service.Expose[0] != "6333" || service.Expose[1] != "6334" {
		return errors.New("unexpected exposed ports")
	}
	if len(service.Ports) != 0 || service.NetworkMode != "" || service.PIDMode != "" || service.IPCMode != "" || service.User != "" || service.Command != nil || service.Entrypoint != nil || len(service.VolumesFrom) != 0 || service.Privileged || len(service.CapAdd) != 0 || len(service.Devices) != 0 || len(service.Environment) != 0 || len(service.EnvFile) != 0 || len(service.Secrets) != 0 || len(service.ExtraHosts) != 0 {
		return errors.New("published ports, host network, credentials, or elevated container access forbidden")
	}
	var networks []string
	if err := json.Unmarshal(service.Networks, &networks); err != nil {
		var named map[string]any
		if err := json.Unmarshal(service.Networks, &named); err != nil {
			return errors.New("invalid service networks")
		}
		for name := range named {
			networks = append(networks, name)
		}
	}
	if len(networks) != 1 || networks[0] != "qdrant-go-private" {
		return errors.New("unexpected service network")
	}
	network := model.Networks["qdrant-go-private"]
	if !network.Internal || network.Driver != "bridge" || network.Name != "ragflow-go-lab_qdrant-go-private" {
		return errors.New("lab network must be a dedicated internal bridge")
	}
	if len(service.Volumes) != 2 {
		return errors.New("unexpected mount count")
	}
	seenStorage, seenConfig := false, false
	for _, mount := range service.Volumes {
		switch mount.Target {
		case "/qdrant/storage":
			seenStorage = mount.Type == "bind" && mount.Source == labLink && !mount.ReadOnly && mount.Bind.CreateHostPath != nil && !*mount.Bind.CreateHostPath
		case "/qdrant/config/production.yaml":
			seenConfig = mount.Type == "bind" && mount.Source == labConfig && mount.ReadOnly && mount.Bind.CreateHostPath != nil && !*mount.Bind.CreateHostPath
		default:
			return fmt.Errorf("unexpected mount target %q", mount.Target)
		}
	}
	if !seenStorage || !seenConfig {
		return errors.New("storage or read-only lab config mount differs from policy")
	}
	if service.CPUs != 2 || service.PidsLimit != 256 || !isFourGiB(service.MemLimit) || !isFourGiB(service.MemswapLimit) {
		return errors.New("resource limits differ from lab policy")
	}
	if service.Logging.Driver != "json-file" || service.Logging.Options["max-size"] != "10m" || service.Logging.Options["max-file"] != "3" {
		return errors.New("log limits differ from lab policy")
	}
	if len(service.Blkio.Read) != 1 || len(service.Blkio.Write) != 1 || service.Blkio.Read[0] != (deviceRate{Path: "/dev/sda", Rate: "20971520"}) || service.Blkio.Write[0] != (deviceRate{Path: "/dev/sda", Rate: "10485760"}) {
		return errors.New("SATA disk I/O throttles differ from lab policy")
	}
	return nil
}

func isFourGiB(value any) bool {
	switch n := value.(type) {
	case float64:
		return n == 4294967296
	case string:
		return n == "4g" || n == "4294967296"
	default:
		return false
	}
}

func validateStorage(minDataFreeGiB, minRootFreeGiB uint64) error {
	if minDataFreeGiB < 100 || minRootFreeGiB < 30 {
		return errors.New("minimum reserves are 100 GiB data and 30 GiB root")
	}
	resolved, err := validateStorageLink(labLink, labData)
	if err != nil {
		return err
	}
	dataInfo, err := os.Stat(resolved)
	if err != nil || !dataInfo.IsDir() {
		return errors.New("lab data target must exist as a directory")
	}
	rootInfo, err := os.Stat("/")
	if err != nil {
		return err
	}
	dataDevice, dataOK := dataInfo.Sys().(*syscall.Stat_t)
	rootDevice, rootOK := rootInfo.Sys().(*syscall.Stat_t)
	if !dataOK || !rootOK || dataDevice.Dev == rootDevice.Dev {
		return errors.New("lab data must be on a filesystem separate from root")
	}
	var dataFS, rootFS syscall.Statfs_t
	if err := syscall.Statfs(resolved, &dataFS); err != nil {
		return err
	}
	if err := syscall.Statfs("/", &rootFS); err != nil {
		return err
	}
	if dataFS.Flags&linuxReadOnlyFlag != 0 || syscall.Access(resolved, linuxWriteAccess) != nil {
		return errors.New("approved lab data directory is not writable by the current user")
	}
	return checkStorageFacts(dataDevice.Dev, rootDevice.Dev, dataFS.Bavail*uint64(dataFS.Bsize), rootFS.Bavail*uint64(rootFS.Bsize), minDataFreeGiB, minRootFreeGiB)
}

func validateStorageLink(link, expected string) (string, error) {
	info, err := os.Lstat(link)
	if err != nil {
		return "", err
	}
	if info.Mode()&os.ModeSymlink == 0 {
		return "", errors.New("lab storage path must be the approved symlink")
	}
	target, err := os.Readlink(link)
	if err != nil || target != expected {
		return "", errors.New("lab symlink target differs from approved child directory")
	}
	resolved, err := filepath.EvalSymlinks(link)
	if err != nil || resolved != expected {
		return "", errors.New("lab storage resolves outside approved child directory")
	}
	return resolved, nil
}

func checkStorageFacts(dataDevice, rootDevice, dataFree, rootFree, minDataFreeGiB, minRootFreeGiB uint64) error {
	const gib = uint64(1024 * 1024 * 1024)
	if dataDevice == rootDevice {
		return errors.New("lab data shares root filesystem")
	}
	if minDataFreeGiB < 100 || minRootFreeGiB < 30 || dataFree < minDataFreeGiB*gib || rootFree < minRootFreeGiB*gib {
		return fmt.Errorf("disk reserve failed: data %d/%d GiB, root %d/%d GiB", dataFree/gib, minDataFreeGiB, rootFree/gib, minRootFreeGiB)
	}
	return nil
}

func validateContainerInspect(data []byte, expectedData string) error {
	var containers []struct {
		Name   string `json:"Name"`
		Config struct {
			Image  string            `json:"Image"`
			Labels map[string]string `json:"Labels"`
		} `json:"Config"`
		NetworkSettings struct {
			Networks map[string]any `json:"Networks"`
		} `json:"NetworkSettings"`
		HostConfig struct {
			PortBindings map[string]any `json:"PortBindings"`
			NetworkMode  string         `json:"NetworkMode"`
			Memory       int64          `json:"Memory"`
			MemorySwap   int64          `json:"MemorySwap"`
			NanoCPUs     int64          `json:"NanoCpus"`
			PidsLimit    int64          `json:"PidsLimit"`
			LogConfig    struct {
				Type   string            `json:"Type"`
				Config map[string]string `json:"Config"`
			} `json:"LogConfig"`
			ReadBPS  []runtimeRate `json:"BlkioDeviceReadBps"`
			WriteBPS []runtimeRate `json:"BlkioDeviceWriteBps"`
		} `json:"HostConfig"`
		Mounts []struct {
			Type        string `json:"Type"`
			Name        string `json:"Name"`
			Source      string `json:"Source"`
			Destination string `json:"Destination"`
			RW          bool   `json:"RW"`
		} `json:"Mounts"`
	}
	if err := json.Unmarshal(data, &containers); err != nil {
		return err
	}
	if len(containers) != 1 {
		return errors.New("unexpected container inspection result")
	}
	container := containers[0]
	if err := validateContainerIdentity(container.Name, container.Config.Image, container.Config.Labels, container.NetworkSettings.Networks, container.HostConfig.PortBindings); err != nil {
		return err
	}
	if container.HostConfig.NetworkMode != "ragflow-go-lab_qdrant-go-private" || container.HostConfig.Memory != 4294967296 || container.HostConfig.MemorySwap != 4294967296 || container.HostConfig.NanoCPUs != 2000000000 || container.HostConfig.PidsLimit != 256 {
		return errors.New("existing container resource or network limits differ")
	}
	if container.HostConfig.LogConfig.Type != "json-file" || container.HostConfig.LogConfig.Config["max-size"] != "10m" || container.HostConfig.LogConfig.Config["max-file"] != "3" {
		return errors.New("existing container log limits differ")
	}
	if len(container.HostConfig.ReadBPS) != 1 || len(container.HostConfig.WriteBPS) != 1 || container.HostConfig.ReadBPS[0] != (runtimeRate{Path: "/dev/sda", Rate: 20971520}) || container.HostConfig.WriteBPS[0] != (runtimeRate{Path: "/dev/sda", Rate: 10485760}) {
		return errors.New("existing container I/O throttles differ")
	}
	if len(container.Mounts) != 2 {
		return errors.New("existing container has unexpected mounts")
	}
	seenData, seenConfig := false, false
	for _, mount := range container.Mounts {
		switch mount.Destination {
		case "/qdrant/storage":
			resolved, err := filepath.EvalSymlinks(mount.Source)
			seenData = err == nil && resolved == expectedData && mount.Type == "bind" && mount.RW
		case "/qdrant/config/production.yaml":
			seenConfig = mount.Type == "bind" && mount.Source == labConfig && !mount.RW
		default:
			return errors.New("existing container has unexpected mount target")
		}
	}
	if !seenData || !seenConfig {
		return errors.New("existing container mount policy differs")
	}
	return nil
}

type runtimeRate struct {
	Path string `json:"Path"`
	Rate uint64 `json:"Rate"`
}

func validateContainerIdentity(name, image string, labels map[string]string, networks map[string]any, ports map[string]any) error {
	if name != "/qdrant-go" || image != labImage || labels["com.docker.compose.project"] != labProject || labels["com.docker.compose.service"] != "qdrant-go" {
		return errors.New("existing container has unexpected target, image, or project")
	}
	if len(networks) != 1 || networks["ragflow-go-lab_qdrant-go-private"] == nil || len(ports) != 0 {
		return errors.New("existing container has unexpected network or published port")
	}
	return nil
}

func validateExistingContainer(runtime bool) error {
	ids, err := exec.Command("docker", "ps", "-a", "--filter", "name=^/qdrant-go$", "--format", "{{.ID}}").Output()
	if err != nil {
		return fmt.Errorf("list existing lab target: %w", err)
	}
	if strings.TrimSpace(string(ids)) == "" {
		if runtime {
			return errors.New("runtime gate requires a recreated lab container")
		}
		return nil
	}
	if len(strings.Fields(string(ids))) != 1 {
		return errors.New("multiple containers match lab target")
	}
	out, err := exec.Command("docker", "inspect", "--type", "container", strings.TrimSpace(string(ids))).Output()
	if err != nil {
		return fmt.Errorf("inspect existing lab target: %w", err)
	}
	if !runtime {
		var containers []struct {
			Name   string `json:"Name"`
			Config struct {
				Image  string            `json:"Image"`
				Labels map[string]string `json:"Labels"`
			} `json:"Config"`
			NetworkSettings struct {
				Networks map[string]any `json:"Networks"`
			} `json:"NetworkSettings"`
			HostConfig struct {
				PortBindings map[string]any `json:"PortBindings"`
			} `json:"HostConfig"`
		}
		if err := json.Unmarshal(out, &containers); err != nil || len(containers) != 1 {
			return errors.New("cannot verify existing container identity")
		}
		c := containers[0]
		if err := validateContainerIdentity(c.Name, c.Config.Image, c.Config.Labels, c.NetworkSettings.Networks, c.HostConfig.PortBindings); err != nil {
			return err
		}
		if err := validateContainerInspect(out, labData); err != nil {
			fmt.Fprintln(os.Stderr, "PENDING: existing lab container uses the old storage/configuration; reconfiguration and runtime gate remain open")
		}
		return nil
	}
	return validateContainerInspect(out, labData)
}

func runPreflight(args []string) error {
	flags := flag.NewFlagSet("preflight", flag.ContinueOnError)
	composeJSON := flags.String("compose-json", "", "effective docker compose config --format json file")
	stage := flags.String("stage", "planned", "config, planned, or runtime")
	minDataFreeGiB := flags.Uint64("min-data-free-gib", 100, "minimum data disk reserve, at least 100 GiB")
	minRootFreeGiB := flags.Uint64("min-root-free-gib", 30, "minimum root disk reserve, at least 30 GiB")
	if err := flags.Parse(args); err != nil {
		return err
	}
	if *composeJSON == "" {
		return errors.New("--compose-json is required")
	}
	data, err := os.ReadFile(*composeJSON)
	if err != nil {
		return err
	}
	if err := validateCompose(data); err != nil {
		return err
	}
	if *stage == "config" {
		_, err = fmt.Fprintln(os.Stdout, "CONFIG PASS: effective Compose only; storage and runtime gates pending")
		return err
	}
	if *stage != "planned" && *stage != "runtime" {
		return errors.New("--stage must be config, planned, or runtime")
	}
	if err := validateStorage(*minDataFreeGiB, *minRootFreeGiB); err != nil {
		return err
	}
	if err := validateExistingContainer(*stage == "runtime"); err != nil {
		return err
	}
	if *stage == "planned" {
		_, err = fmt.Fprintln(os.Stdout, "PLANNED PASS: Compose and approved storage checked; runtime gate remains pending")
	} else {
		_, err = fmt.Fprintln(os.Stdout, "RUNTIME PASS: Compose, storage, and container metadata checked; corpus writes require separate gates")
	}
	return err
}
