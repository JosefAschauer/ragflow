package main

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"sort"
	"strings"
	"time"
)

type fileHash struct {
	Path   string `json:"path"`
	SHA256 string `json:"sha256,omitempty"`
	State  string `json:"state,omitempty"`
}

type dockerMetadata struct {
	ID     string `json:"id"`
	Name   string `json:"name"`
	Image  string `json:"image_digest"`
	Status string `json:"status"`
}

type baselineManifest struct {
	CapturedAtUTC string           `json:"captured_at_utc"`
	SourceRoot    string           `json:"source_root"`
	Head          string           `json:"head"`
	HeadTree      string           `json:"head_tree"`
	TrackedDirty  []fileHash       `json:"tracked_dirty"`
	Untracked     []fileHash       `json:"untracked"`
	Artifacts     []fileHash       `json:"artifacts"`
	Docker        []dockerMetadata `json:"docker,omitempty"`
	Limitations   []string         `json:"limitations"`
}

func gitOutput(root string, args ...string) ([]byte, error) {
	cmd := exec.Command("git", append([]string{"-C", root}, args...)...)
	out, err := cmd.Output()
	if err != nil {
		return nil, fmt.Errorf("git %s: %w", strings.Join(args, " "), err)
	}
	return out, nil
}

func gitPaths(root string, args ...string) ([]string, error) {
	out, err := gitOutput(root, args...)
	if err != nil {
		return nil, err
	}
	var paths []string
	for _, path := range strings.Split(string(out), "\x00") {
		if path != "" {
			paths = append(paths, path)
		}
	}
	return paths, nil
}

func hashPath(root, path string) (fileHash, error) {
	record := fileHash{Path: path}
	abs := filepath.Join(root, path)
	info, err := os.Lstat(abs)
	if errors.Is(err, os.ErrNotExist) {
		record.State = "deleted"
		return record, nil
	}
	if err != nil {
		return record, err
	}
	hash := sha256.New()
	if info.Mode()&os.ModeSymlink != 0 {
		target, err := os.Readlink(abs)
		if err != nil {
			return record, err
		}
		_, err = io.WriteString(hash, target)
		if err != nil {
			return record, err
		}
		record.State = "symlink_target_hash"
	} else if info.IsDir() {
		err := filepath.WalkDir(abs, func(child string, entry os.DirEntry, walkErr error) error {
			if walkErr != nil {
				return walkErr
			}
			if entry.IsDir() {
				return nil
			}
			rel, err := filepath.Rel(root, child)
			if err != nil {
				return err
			}
			part, err := hashPath(root, rel)
			if err != nil {
				return err
			}
			_, err = io.WriteString(hash, filepath.ToSlash(rel)+"\x00"+part.SHA256+"\x00"+part.State+"\n")
			return err
		})
		if err != nil {
			return record, err
		}
		record.State = "directory_tree_hash"
	} else if info.Mode().IsRegular() {
		file, err := os.Open(abs)
		if err != nil {
			return record, err
		}
		_, copyErr := io.Copy(hash, file)
		closeErr := file.Close()
		if copyErr != nil {
			return record, copyErr
		}
		if closeErr != nil {
			return record, closeErr
		}
		record.State = "present"
	} else {
		return record, fmt.Errorf("unsupported source path type: %s", path)
	}
	record.SHA256 = hex.EncodeToString(hash.Sum(nil))
	return record, nil
}

func hashes(root string, paths []string) ([]fileHash, error) {
	sort.Strings(paths)
	result := make([]fileHash, 0, len(paths))
	for _, path := range paths {
		record, err := hashPath(root, path)
		if err != nil {
			return nil, fmt.Errorf("hash %s: %w", path, err)
		}
		result = append(result, record)
	}
	return result, nil
}

func captureBaseline(root string, dockerContainer string) (baselineManifest, error) {
	root, err := filepath.Abs(root)
	if err != nil {
		return baselineManifest{}, err
	}
	manifest := baselineManifest{CapturedAtUTC: time.Now().UTC().Format(time.RFC3339), SourceRoot: root,
		Limitations: []string{"Read-only filesystem snapshot; no cold backup, running-image proof, database schema, Qdrant schema, or runtime parity."}}
	for _, spec := range []struct {
		args []string
		dst  *string
	}{{[]string{"rev-parse", "HEAD"}, &manifest.Head}, {[]string{"rev-parse", "HEAD^{tree}"}, &manifest.HeadTree}} {
		out, err := gitOutput(root, spec.args...)
		if err != nil {
			return manifest, err
		}
		*spec.dst = strings.TrimSpace(string(out))
	}
	changed, err := gitPaths(root, "diff", "--name-only", "-z", "HEAD", "--")
	if err != nil {
		return manifest, err
	}
	untracked, err := gitPaths(root, "ls-files", "--others", "--exclude-standard", "-z")
	if err != nil {
		return manifest, err
	}
	manifest.TrackedDirty, err = hashes(root, changed)
	if err != nil {
		return manifest, err
	}
	manifest.Untracked, err = hashes(root, untracked)
	if err != nil {
		return manifest, err
	}
	// This allowlist avoids copying or printing configuration and secret contents.
	artifacts := []string{"go.mod", "go.sum", "uv.lock", "pyproject.toml", "web/package.json", "web/package-lock.json", "web/dist", "docker/compose.qdrant-go.yml"}
	manifest.Artifacts, err = hashes(root, artifacts)
	if err != nil {
		return manifest, err
	}
	if dockerContainer != "" {
		manifest.Docker, err = inspectDocker(dockerContainer)
		if err != nil {
			return manifest, err
		}
	}
	return manifest, nil
}

func inspectDocker(name string) ([]dockerMetadata, error) {
	if name != "qdrant-go" {
		return nil, fmt.Errorf("Docker metadata target %q is not allowlisted", name)
	}
	out, err := exec.Command("docker", "inspect", "--type", "container", name).Output()
	if err != nil {
		return nil, fmt.Errorf("docker inspect %s: %w", name, err)
	}
	var raw []struct {
		ID    string `json:"Id"`
		Name  string `json:"Name"`
		Image string `json:"Image"`
		State struct {
			Status string `json:"Status"`
		} `json:"State"`
	}
	if err := json.Unmarshal(out, &raw); err != nil {
		return nil, err
	}
	if len(raw) != 1 || raw[0].Name != "/qdrant-go" {
		return nil, fmt.Errorf("unexpected Docker inspection target")
	}
	return []dockerMetadata{{ID: raw[0].ID, Name: raw[0].Name, Image: raw[0].Image, Status: raw[0].State.Status}}, nil
}

func runBaseline(args []string) error {
	flags := flag.NewFlagSet("baseline", flag.ContinueOnError)
	root := flags.String("source", "/home/jo/rf/ragflow_p1", "read-only source checkout")
	output := flags.String("output", "", "manifest output path")
	container := flags.String("docker-container", "", "optional allowlisted container metadata: qdrant-go")
	if err := flags.Parse(args); err != nil {
		return err
	}
	if *output == "" {
		return errors.New("--output is required")
	}
	manifest, err := captureBaseline(*root, *container)
	if err != nil {
		return err
	}
	data, err := json.MarshalIndent(manifest, "", "  ")
	if err != nil {
		return err
	}
	data = append(data, '\n')
	return os.WriteFile(*output, data, 0644)
}
