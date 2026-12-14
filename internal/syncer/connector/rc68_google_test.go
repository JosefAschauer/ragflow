//
// Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//     http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.
//

package connector

import (
	"context"
	"errors"
	"io"
	"net/http"
	"testing"
	"time"
)

const (
	rc68DailyLimitBody  = `{"error":{"errors":[{"reason":"dailyLimitExceeded"}]}}`
	rc68ResourceExhaust = `{"error":{"status":"RESOURCE_EXHAUSTED"}}`
	rc68PermissionBody  = `{"error":{"errors":[{"reason":"forbidden"}],"status":"PERMISSION_DENIED"}}`
)

func rc68Forbidden(body string) googleHTTPError {
	return googleHTTPError{status: http.StatusForbidden, body: body}
}

func rc68DriveConnector(t *testing.T, config map[string]any) *GoogleDriveConnector {
	t.Helper()
	config["batch_size"] = 10
	config["credentials"] = map[string]any{
		"google_primary_admin": "admin@example.com",
		"google_tokens":        `{"client_id":"client","client_secret":"secret","refresh_token":"refresh"}`,
	}
	c, err := NewGoogleDriveConnector(config)
	if err != nil {
		t.Fatalf("NewGoogleDriveConnector failed: %v", err)
	}
	return c
}

func rc68MyDrive(t *testing.T) *GoogleDriveConnector {
	return rc68DriveConnector(t, map[string]any{"my_drive_emails": "admin@example.com"})
}

func rc68FolderDrive(t *testing.T) *GoogleDriveConnector {
	return rc68DriveConnector(t, map[string]any{"shared_folder_urls": "https://drive.google.com/drive/folders/root-folder"})
}

func rc68EmptyPage(ctx context.Context, userEmail string, request googleDriveListRequest) (googleDriveFilePage, error) {
	return googleDriveFilePage{}, nil
}

func rc68FailList(err error, calls *int) func(context.Context, string, googleDriveListRequest) (googleDriveFilePage, error) {
	return func(ctx context.Context, userEmail string, request googleDriveListRequest) (googleDriveFilePage, error) {
		if calls != nil {
			*calls++
		}
		return googleDriveFilePage{}, err
	}
}

func rc68FailFolders(err error) func(context.Context, string, string) ([]string, error) {
	return func(ctx context.Context, userEmail, parentID string) ([]string, error) { return nil, err }
}

// rc68WantHTTPError fails unless err is the injected Google error, returned unchanged.
func rc68WantHTTPError(t *testing.T, err error, want googleHTTPError) {
	t.Helper()
	got, ok := err.(googleHTTPError)
	if !ok || got != want {
		t.Fatalf("err = %#v, want %#v", err, want)
	}
}

// G1: a dailyLimitExceeded reason is a rate limit.
func TestRC68G1_DailyLimitReasonIsRateLimited(t *testing.T) {
	err := rc68Forbidden(rc68DailyLimitBody)
	if !isGoogleRateLimited(err) {
		t.Fatalf("isGoogleRateLimited = false")
	}
	if isGooglePermissionDeniedOrNotFound(err) {
		t.Fatalf("a rate limit must not read as permission denied")
	}
}

// G2: a RESOURCE_EXHAUSTED status is a rate limit.
func TestRC68G2_ResourceExhaustedStatusIsRateLimited(t *testing.T) {
	err := rc68Forbidden(rc68ResourceExhaust)
	if !isGoogleRateLimited(err) {
		t.Fatalf("isGoogleRateLimited = false")
	}
	if isGooglePermissionDeniedOrNotFound(err) {
		t.Fatalf("a rate limit must not read as permission denied")
	}
}

// G3: a real permission 403 is not a rate limit.
func TestRC68G3_PermissionDeniedIsNotRateLimited(t *testing.T) {
	err := rc68Forbidden(rc68PermissionBody)
	if isGoogleRateLimited(err) {
		t.Fatalf("isGoogleRateLimited = true for a permission 403")
	}
	if !isGooglePermissionDeniedOrNotFound(err) {
		t.Fatalf("isGooglePermissionDeniedOrNotFound = false for a permission 403")
	}
}

// G4: the Drive list retries a reason-only rate limit and then returns the error; the scope is not skipped.
// It runs with the real retry delay (about 1.4 s).
func TestRC68G4_DriveListRetriesReasonRateLimit(t *testing.T) {
	c := rc68MyDrive(t)
	calls := 0
	want := rc68Forbidden(rc68DailyLimitBody)
	c.listFiles = rc68FailList(want, &calls)
	session, err := c.OpenSync(t.Context(), SyncRequest{FromBeginning: true})
	if err != nil {
		t.Fatalf("OpenSync failed: %v", err)
	}
	_, err = session.NextBatch(t.Context())
	rc68WantHTTPError(t, err, want)
	if calls != googleDriveListRetryCount {
		t.Fatalf("list calls = %d, want %d", calls, googleDriveListRetryCount)
	}
}

// G5: a rate-limited child-folder listing fails the sync instead of dropping the subfolders.
func TestRC68G5_DriveFolderChildrenRateLimitFails(t *testing.T) {
	c := rc68FolderDrive(t)
	c.listFiles = rc68EmptyPage
	want := rc68Forbidden(rc68DailyLimitBody)
	c.listFolders = rc68FailFolders(want)
	session, err := c.OpenSync(t.Context(), SyncRequest{FromBeginning: true})
	if err != nil {
		t.Fatalf("OpenSync failed: %v", err)
	}
	_, err = session.NextBatch(t.Context())
	rc68WantHTTPError(t, err, want)
}

// G6: a rate-limited prune page returns the error, so DeleteStale is never reached on a partial snapshot.
func TestRC68G6_DrivePruneListRateLimitFails(t *testing.T) {
	c := rc68MyDrive(t)
	want := rc68Forbidden(rc68ResourceExhaust)
	c.listFiles = rc68FailList(want, nil)
	session, err := c.OpenPrune(t.Context(), PruneRequest{})
	if err != nil {
		t.Fatalf("OpenPrune failed: %v", err)
	}
	_, err = session.NextBatch(t.Context())
	rc68WantHTTPError(t, err, want)
}

// G7: a rate-limited prune child-folder listing returns the error.
func TestRC68G7_DrivePruneFolderChildrenRateLimitFails(t *testing.T) {
	c := rc68FolderDrive(t)
	c.listFiles = rc68EmptyPage
	want := rc68Forbidden(rc68DailyLimitBody)
	c.listFolders = rc68FailFolders(want)
	session, err := c.OpenPrune(t.Context(), PruneRequest{})
	if err != nil {
		t.Fatalf("OpenPrune failed: %v", err)
	}
	_, err = session.NextBatch(t.Context())
	rc68WantHTTPError(t, err, want)
}

// G8: a rate-limited Gmail thread fetch fails the page instead of skipping the thread.
func TestRC68G8_GmailThreadRateLimitFails(t *testing.T) {
	connector := newFixtureGmailConnector()
	want := rc68Forbidden(rc68DailyLimitBody)
	connector.GmailConnector.getThread = func(ctx context.Context, userEmail, threadID string) (gmailThread, error) {
		return gmailThread{}, want
	}
	session, err := connector.OpenSync(t.Context(), SyncRequest{FromBeginning: true})
	if err != nil {
		t.Fatalf("OpenSync failed: %v", err)
	}
	_, err = session.NextBatch(t.Context())
	rc68WantHTTPError(t, err, want)
}

// G9: a real permission 403 on a Drive listing still skips the scope.
func TestRC68G9_DrivePermissionDeniedSkipsScope(t *testing.T) {
	c := rc68MyDrive(t)
	calls := 0
	c.listFiles = rc68FailList(rc68Forbidden(rc68PermissionBody), &calls)
	session, err := c.OpenSync(t.Context(), SyncRequest{FromBeginning: true})
	if err != nil {
		t.Fatalf("OpenSync failed: %v", err)
	}
	start := time.Now()
	if _, err = session.NextBatch(t.Context()); !errors.Is(err, io.EOF) {
		t.Fatalf("NextBatch = %v, want EOF after the scope is skipped", err)
	}
	if calls != 1 {
		t.Fatalf("list calls = %d, want 1 (a permission error is not retried)", calls)
	}
	if time.Since(start) > googleDriveListRetryBaseDelay {
		t.Fatalf("skip took %s, a permission 403 must not back off", time.Since(start))
	}
}
