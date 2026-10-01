package main

import (
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

const validComposeJSON = `{
  "name":"ragflow-go-lab",
  "services":{"qdrant-go":{
    "image":"qdrant/qdrant@sha256:057ee3a8da769fe7310dd3537b4dc7583bf87a95ce8ac43c0af5a46bc580d1fc",
    "container_name":"qdrant-go","restart":"no","networks":{"qdrant-go-private":null},
    "expose":["6333","6334"],
    "cpus":2,"pids_limit":256,"mem_limit":"4294967296","memswap_limit":"4294967296",
    "blkio_config":{"device_read_bps":[{"Path":"/dev/sda","Rate":"20971520"}],"device_write_bps":[{"Path":"/dev/sda","Rate":"10485760"}]},
    "logging":{"driver":"json-file","options":{"max-size":"10m","max-file":"3"}},
    "volumes":[
      {"type":"bind","source":"/home/jo/rf/qdrant_go_data","target":"/qdrant/storage","bind":{"create_host_path":false}},
      {"type":"bind","source":"/home/jo/rf/config_go/qdrant-go.yaml","target":"/qdrant/config/production.yaml","read_only":true,"bind":{"create_host_path":false}}
    ]
  }},
  "networks":{"qdrant-go-private":{"name":"ragflow-go-lab_qdrant-go-private","driver":"bridge","internal":true,"ipam":{}}}
}`

func TestValidateCompose(t *testing.T) {
	if err := validateCompose([]byte(validComposeJSON)); err != nil {
		t.Fatalf("valid lab rejected: %v", err)
	}
	tests := map[string][2]string{
		"production bind":    {`"source":"/home/jo/rf/config_go/qdrant-go.yaml"`, `"source":"/home/jo/rf/ragflow_p1/docker/.env"`},
		"external network":   {`"internal":true`, `"internal":false`},
		"production network": {`"ragflow-go-lab_qdrant-go-private"`, `"ragflow_default"`},
		"published port":     {`"restart":"no"`, `"restart":"no","ports":[{"published":6333,"target":6333}]`},
		"wrong image":        {`"image":"qdrant/qdrant@sha256:057ee3a8da769fe7310dd3537b4dc7583bf87a95ce8ac43c0af5a46bc580d1fc"`, `"image":"qdrant/qdrant:latest"`},
		"wrong project":      {`"name":"ragflow-go-lab"`, `"name":"ragflow"`},
		"wrong container":    {`"container_name":"qdrant-go"`, `"container_name":"ragflow-qdrant"`},
		"writable config":    {`"read_only":true`, `"read_only":false`},
		"host path creation": {`"create_host_path":false`, `"create_host_path":true`},
		"missing guard":      {`"create_host_path":false`, `"other":false`},
		"credentials":        {`"restart":"no"`, `"restart":"no","environment":{"PASSWORD":"secret"}`},
		"unbounded logs":     {`"max-size":"10m"`, `"max-size":"1g"`},
		"volume opts":        {`"internal":true`, `"internal":true,"driver_opts":{"type":"none"}`},
		"config injection":   {`"internal":true`, `"internal":true,"configs":{"source":"secret"}`},
		"security opt":       {`"restart":"no"`, `"restart":"no","security_opt":["seccomp=unconfined"]`},
		"deploy override":    {`"restart":"no"`, `"restart":"no","deploy":{"resources":{}}`},
		"network aliases":    {`"qdrant-go-private":null`, `"qdrant-go-private":{"aliases":["production"]}`},
		"throttle removed":   {`"Rate":"20971520"`, `"Rate":"0"`},
	}
	for name, replacement := range tests {
		t.Run(name, func(t *testing.T) {
			bad := strings.Replace(validComposeJSON, replacement[0], replacement[1], 1)
			if bad == validComposeJSON {
				t.Fatal("test fixture replacement missed")
			}
			if err := validateCompose([]byte(bad)); err == nil {
				t.Fatal("unsafe configuration accepted")
			}
		})
	}
}

func TestStorageReserve(t *testing.T) {
	const gib = uint64(1024 * 1024 * 1024)
	if err := checkStorageFacts(1, 1, 120*gib, 65*gib, 100, 30); err == nil {
		t.Fatal("shared root disk accepted")
	}
	if err := checkStorageFacts(2, 1, 66*gib, 65*gib, 100, 30); err == nil {
		t.Fatal("insufficient disk reserve accepted")
	}
	if err := checkStorageFacts(2, 1, 120*gib, 20*gib, 100, 30); err == nil {
		t.Fatal("insufficient root reserve accepted")
	}
	if err := checkStorageFacts(2, 1, 120*gib, 65*gib, 100, 30); err != nil {
		t.Fatalf("dedicated disk rejected: %v", err)
	}
}

func TestValidateStorageLink(t *testing.T) {
	root := t.TempDir()
	approved := filepath.Join(root, "approved")
	if err := os.Mkdir(approved, 0700); err != nil {
		t.Fatal(err)
	}
	link := filepath.Join(root, "link")
	if err := os.Symlink(approved, link); err != nil {
		t.Fatal(err)
	}
	if resolved, err := validateStorageLink(link, approved); err != nil || resolved != approved {
		t.Fatalf("approved symlink rejected: %s, %v", resolved, err)
	}
	if _, err := validateStorageLink(link, filepath.Join(root, "production")); err == nil {
		t.Fatal("wrong symlink target accepted")
	}
	if _, err := validateStorageLink(approved, approved); err == nil {
		t.Fatal("directory accepted without symlink")
	}
}

func TestValidateExistingContainer(t *testing.T) {
	dataPath := t.TempDir()
	valid := fmt.Sprintf(`[{"Name":"/qdrant-go","Config":{"Image":"qdrant/qdrant@sha256:057ee3a8da769fe7310dd3537b4dc7583bf87a95ce8ac43c0af5a46bc580d1fc","Labels":{"com.docker.compose.project":"ragflow-go-lab","com.docker.compose.service":"qdrant-go"}},"NetworkSettings":{"Networks":{"ragflow-go-lab_qdrant-go-private":{}}},"HostConfig":{"PortBindings":{},"NetworkMode":"ragflow-go-lab_qdrant-go-private","Memory":4294967296,"MemorySwap":4294967296,"NanoCpus":2000000000,"PidsLimit":256,"LogConfig":{"Type":"json-file","Config":{"max-size":"10m","max-file":"3"}},"BlkioDeviceReadBps":[{"Path":"/dev/sda","Rate":20971520}],"BlkioDeviceWriteBps":[{"Path":"/dev/sda","Rate":10485760}]},"Mounts":[{"Type":"bind","Source":%q,"Destination":"/qdrant/storage","RW":true},{"Type":"bind","Source":"/home/jo/rf/config_go/qdrant-go.yaml","Destination":"/qdrant/config/production.yaml","RW":false}]}]`, dataPath)
	if err := validateContainerInspect([]byte(valid), dataPath); err != nil {
		t.Fatalf("correct container rejected: %v", err)
	}
	for name, replacement := range map[string][2]string{
		"project":  {`"com.docker.compose.project":"ragflow-go-lab"`, `"com.docker.compose.project":"ragflow"`},
		"network":  {`"ragflow-go-lab_qdrant-go-private":{}`, `"ragflow_default":{}`},
		"port":     {`"PortBindings":{}`, `"PortBindings":{"6333/tcp":[{"HostPort":"6333"}]}`},
		"mount":    {`"Source":"/home/jo/rf/config_go/qdrant-go.yaml"`, `"Source":"/home/jo/rf/ragflow_p1/docker/.env"`},
		"memory":   {`"Memory":4294967296`, `"Memory":0`},
		"throttle": {`"Rate":20971520`, `"Rate":0`},
	} {
		t.Run(name, func(t *testing.T) {
			if err := validateContainerInspect([]byte(strings.Replace(valid, replacement[0], replacement[1], 1)), dataPath); err == nil {
				t.Fatal("unsafe existing container accepted")
			}
		})
	}
	oldMount := strings.Replace(valid, `"Type":"bind","Source":`+fmt.Sprintf("%q", dataPath), `"Type":"volume","Source":`+fmt.Sprintf("%q", dataPath), 1)
	if err := validateContainerInspect([]byte(oldMount), dataPath); err == nil {
		t.Fatal("old named-volume container accepted as runtime-ready")
	}
}
