package storage

import (
	"context"
	"io"
	"net/http"
	"strings"
	"testing"

	gcs "cloud.google.com/go/storage"
	"github.com/aws/aws-sdk-go-v2/aws"
	"github.com/aws/aws-sdk-go-v2/service/s3"
	"github.com/minio/minio-go/v7"
	miniocreds "github.com/minio/minio-go/v7/pkg/credentials"
	"google.golang.org/api/option"
)

// sizeCase is one stat answer and the ObjectSize result it must give: a
// missing object is (0, false, nil); any other failure is an error, never a
// size or a missing object.
type sizeCase struct {
	name    string
	answer  func(*http.Request) *http.Response
	size    int64
	exists  bool
	wantErr bool
}

func checkObjectSize(t *testing.T, test sizeCase, size int64, exists bool, err error) {
	t.Helper()
	if test.wantErr {
		if err == nil || exists || size != 0 {
			t.Fatalf("%s: got (%d, %v, %v), want an error", test.name, size, exists, err)
		}
		return
	}
	if err != nil || exists != test.exists || size != test.size {
		t.Fatalf("%s: got (%d, %v, %v), want (%d, %v, nil)", test.name, size, exists, err, test.size, test.exists)
	}
}

func headAnswer(status int, header map[string]string) func(*http.Request) *http.Response {
	return func(*http.Request) *http.Response {
		resp := &http.Response{StatusCode: status, Header: make(http.Header), Body: io.NopCloser(strings.NewReader(""))}
		for key, value := range header {
			resp.Header.Set(key, value)
		}
		return resp
	}
}

func xmlError(status int, code string) func(*http.Request) *http.Response {
	return func(*http.Request) *http.Response {
		return s3Response(status, `<Error><Code>`+code+`</Code></Error>`)
	}
}

// s3SizeCases are the HeadObject answers both S3 and OSS must read the same way.
var s3SizeCases = []sizeCase{
	{name: "present", answer: headAnswer(http.StatusOK, map[string]string{"Content-Length": "42"}), size: 42, exists: true},
	{name: "empty object", answer: headAnswer(http.StatusOK, map[string]string{"Content-Length": "0"}), exists: true},
	{name: "missing key", answer: headAnswer(http.StatusNotFound, nil)},
	{name: "missing bucket", answer: xmlError(http.StatusNotFound, "NoSuchBucket")},
	{name: "no content length", answer: headAnswer(http.StatusOK, nil), wantErr: true},
	{name: "unavailable", answer: xmlError(http.StatusInternalServerError, "InternalError"), wantErr: true},
	{name: "forbidden", answer: headAnswer(http.StatusForbidden, nil), wantErr: true},
}

func TestObjectSizeS3Storage(t *testing.T) {
	for _, test := range s3SizeCases {
		var url string
		storage := newS3TestStorage("us-east-1", func(req *http.Request) (*http.Response, error) {
			if req.Method != http.MethodHead {
				t.Fatalf("%s: unexpected request %s %s", test.name, req.Method, req.URL)
			}
			url = req.URL.Path
			return test.answer(req), nil
		})
		size, exists, err := storage.ObjectSize(t.Context(), "kb01", "doc/file.pdf")
		checkObjectSize(t, test, size, exists, err)
		if url != "/kb01/doc/file.pdf" {
			t.Fatalf("%s: stat %q", test.name, url)
		}
	}
}

// OSS stats the address resolveBucketAndPath gives: the configured bucket and
// prefix, without the logical bucket in the key (as its ObjectExists).
func TestObjectSizeOSSStorage(t *testing.T) {
	for _, test := range s3SizeCases {
		var url string
		client := newS3TestStorage("us-east-1", func(req *http.Request) (*http.Response, error) {
			if req.Method != http.MethodHead {
				t.Fatalf("%s: unexpected request %s %s", test.name, req.Method, req.URL)
			}
			url = req.URL.Path
			return test.answer(req), nil
		}).client
		storage := &OSSStorage{client: client, bucket: "physical", prefixPath: "pre"}
		size, exists, err := storage.ObjectSize(t.Context(), "kb01", "doc/file.pdf")
		checkObjectSize(t, test, size, exists, err)
		if url != "/physical/pre/doc/file.pdf" {
			t.Fatalf("%s: stat %q", test.name, url)
		}
	}
}

// A HeadObject answer without a length is a storage error, not an empty object
// (plan v2.1 A9).
func TestObjectSizeTreatsANilContentLengthAsAnError(t *testing.T) {
	if _, err := headObjectContentLength(&s3.HeadObjectOutput{}); err == nil {
		t.Fatal("nil ContentLength accepted")
	}
	if _, err := headObjectContentLength(&s3.HeadObjectOutput{ContentLength: aws.Int64(-1)}); err == nil {
		t.Fatal("negative ContentLength accepted")
	}
	if size, err := headObjectContentLength(&s3.HeadObjectOutput{ContentLength: aws.Int64(7)}); err != nil || size != 7 {
		t.Fatalf("ContentLength 7: %d %v", size, err)
	}
}

func TestObjectSizeMinioStorage(t *testing.T) {
	modified := map[string]string{"Last-Modified": "Mon, 05 Oct 2026 10:00:00 GMT", "ETag": `"e"`}
	with := func(extra map[string]string) map[string]string {
		out := map[string]string{}
		for key, value := range modified {
			out[key] = value
		}
		for key, value := range extra {
			out[key] = value
		}
		return out
	}
	for _, test := range []sizeCase{
		{name: "present", answer: headAnswer(http.StatusOK, with(map[string]string{"Content-Length": "42"})), size: 42, exists: true},
		{name: "empty object", answer: headAnswer(http.StatusOK, with(map[string]string{"Content-Length": "0"})), exists: true},
		{name: "missing key", answer: headAnswer(http.StatusNotFound, nil)},
		{name: "no content length", answer: headAnswer(http.StatusOK, modified), wantErr: true},
		{name: "unavailable", answer: headAnswer(http.StatusServiceUnavailable, nil), wantErr: true},
		{name: "forbidden", answer: headAnswer(http.StatusForbidden, nil), wantErr: true},
	} {
		var url string
		client, err := minio.New("minio.test", &minio.Options{
			Creds:        miniocreds.NewStaticV4("access", "secret", ""),
			Region:       "us-east-1",
			BucketLookup: minio.BucketLookupPath,
			MaxRetries:   1,
			Transport: s3RoundTripper(func(req *http.Request) (*http.Response, error) {
				if req.Method != http.MethodHead {
					t.Fatalf("%s: unexpected request %s %s", test.name, req.Method, req.URL)
				}
				url = req.URL.Path
				return test.answer(req), nil
			}),
		})
		if err != nil {
			t.Fatal(err)
		}
		storage := &MinioStorage{client: client, bucket: "physical"}
		size, exists, err := storage.ObjectSize(t.Context(), "kb01", "doc/file.pdf")
		checkObjectSize(t, test, size, exists, err)
		if url != "/physical/kb01/doc/file.pdf" {
			t.Fatalf("%s: stat %q", test.name, url)
		}
	}
}

func TestObjectSizeGCSStorage(t *testing.T) {
	jsonAnswer := func(status int, body string) func(*http.Request) *http.Response {
		return func(*http.Request) *http.Response {
			resp := s3Response(status, body)
			resp.Header.Set("Content-Type", "application/json")
			return resp
		}
	}
	for _, test := range []sizeCase{
		{name: "present", answer: jsonAnswer(http.StatusOK, `{"bucket":"kb01","name":"doc/file.pdf","size":"42"}`), size: 42, exists: true},
		{name: "empty object", answer: jsonAnswer(http.StatusOK, `{"bucket":"kb01","name":"doc/file.pdf","size":"0"}`), exists: true},
		{name: "missing", answer: jsonAnswer(http.StatusNotFound, `{"error":{"code":404,"message":"No such object"}}`)},
		{name: "unavailable", answer: jsonAnswer(http.StatusServiceUnavailable, `{"error":{"code":503,"message":"backend"}}`), wantErr: true},
		{name: "forbidden", answer: jsonAnswer(http.StatusForbidden, `{"error":{"code":403,"message":"denied"}}`), wantErr: true},
	} {
		var url string
		client, err := gcs.NewClient(context.Background(),
			option.WithEndpoint("https://gcs.test/storage/v1/"),
			option.WithoutAuthentication(),
			option.WithHTTPClient(&http.Client{Transport: s3RoundTripper(func(req *http.Request) (*http.Response, error) {
				if req.Method != http.MethodGet {
					t.Fatalf("%s: unexpected request %s %s", test.name, req.Method, req.URL)
				}
				url = req.URL.EscapedPath()
				return test.answer(req), nil
			})}))
		if err != nil {
			t.Fatal(err)
		}
		client.SetRetry(gcs.WithPolicy(gcs.RetryNever))
		storage := &GCSStorage{client: client}
		size, exists, err := storage.ObjectSize(t.Context(), "kb01", "doc/file.pdf")
		checkObjectSize(t, test, size, exists, err)
		if url != "/storage/v1/b/kb01/o/doc%2Ffile.pdf" {
			t.Fatalf("%s: stat %q", test.name, url)
		}
	}
}

func TestObjectSizeMemoryStorage(t *testing.T) {
	m := newTestMemory(t)
	ctx := t.Context()
	if err := m.Put(ctx, "kb01", "doc", []byte("hello")); err != nil {
		t.Fatal(err)
	}
	if err := m.Put(ctx, "kb01", "empty", nil); err != nil {
		t.Fatal(err)
	}
	for _, test := range []struct {
		bucket, key string
		size        int64
		exists      bool
	}{
		{"kb01", "doc", 5, true},
		{"kb01", "empty", 0, true},
		{"kb01", "absent", 0, false},
		{"kb02", "doc", 0, false},
	} {
		size, exists, err := m.ObjectSize(ctx, test.bucket, test.key)
		if err != nil || size != test.size || exists != test.exists {
			t.Fatalf("%s/%s: (%d, %v, %v)", test.bucket, test.key, size, exists, err)
		}
	}
	cancelled, cancel := context.WithCancel(ctx)
	cancel()
	if size, exists, err := m.ObjectSize(cancelled, "kb01", "doc"); err == nil || exists || size != 0 {
		t.Fatalf("cancelled context: (%d, %v, %v)", size, exists, err)
	}
}
