//
//  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
//
//  Licensed under the Apache License, Version 2.0 (the "License");
//  you may not use this file except in compliance with the License.
//  You may obtain a copy of the License at
//
//      http://www.apache.org/licenses/LICENSE-2.0
//
//  Unless required by applicable law or agreed to in writing, software
//  distributed under the License is distributed on an "AS IS" BASIS,
//  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
//  See the License for the specific language governing permissions and
//  limitations under the License.
//

//go:build integration

package storage

import (
	"fmt"
	"testing"
	"time"

	"ragflow/internal/utility"

	configpkg "ragflow/internal/server/config"
)

// TestS3StorageCopyIntoMissingBucket copies into a bucket that does not exist
// yet through the S3 client, against the configured MinIO server: the copy
// creates the destination bucket as Put does.
func TestS3StorageCopyIntoMissingBucket(t *testing.T) {
	t.Chdir(utility.GetProjectRoot())
	minioConfig, err := getMinioConfig()
	if err != nil {
		t.Skipf("Skipping test: failed to get MinIO configuration: %v", err)
	}
	scheme := "http"
	if minioConfig.Secure {
		scheme = "https"
	}
	region := minioConfig.Region
	if region == "" {
		region = "us-east-1"
	}
	store, err := NewS3Storage(t.Context(), configpkg.S3Config{
		AccessKey:       minioConfig.User,
		SecretKey:       minioConfig.Password,
		Region:          region,
		EndpointURL:     fmt.Sprintf("%s://%s", scheme, minioConfig.Host),
		AddressingStyle: "path",
	})
	if err != nil {
		t.Skipf("Skipping test: failed to create the S3 client: %v", err)
	}
	if !store.Health(t.Context()) {
		t.Skip("Skipping test: S3 endpoint unavailable")
	}
	suffix := time.Now().UnixNano()
	source := fmt.Sprintf("test-copy-src-%d", suffix)
	target := fmt.Sprintf("test-copy-dst-%d", suffix)
	t.Cleanup(func() {
		_ = store.RemoveBucket(t.Context(), source)
		_ = store.RemoveBucket(t.Context(), target)
	})
	if err := store.Put(t.Context(), source, "report.txt", []byte("report bytes")); err != nil {
		t.Fatalf("Put: %v", err)
	}
	if store.BucketExists(t.Context(), target) {
		t.Fatalf("bucket %s exists before the copy", target)
	}
	if !store.Copy(t.Context(), source, "report.txt", target, "copy.txt") {
		t.Fatal("Copy into a missing bucket failed")
	}
	data, err := store.Get(t.Context(), target, "copy.txt")
	if err != nil || string(data) != "report bytes" {
		t.Fatalf("copied object = %q, %v; want the source bytes", data, err)
	}
}
