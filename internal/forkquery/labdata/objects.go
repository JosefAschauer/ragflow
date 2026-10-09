package labdata

import (
	"bytes"
	"context"
	"errors"
	"fmt"
	"io"
	"net/http"
	"strings"

	"github.com/minio/minio-go/v7"
	"github.com/minio/minio-go/v7/pkg/credentials"
)

// objectRegion is set explicitly so minio-go never asks the bucket for its
// location (plan v2.1 G9: no ?location request on production).
const objectRegion = "us-east-1"

// ObjectStore is a single-bucket MinIO store as both RAGFlow stacks run it:
// the fork's logical (bucket, key) lands in the configured bucket under
// "<prefix>/<bucket>/<key>" (storage.MinioStorage.resolveBucketAndPath).
type ObjectStore struct {
	client *minio.Client
	bucket string
	prefix string
}

// ObjectConfig is a store's endpoint and layout; the credentials are read
// from files and never kept outside the client.
type ObjectConfig struct {
	Endpoint     string
	UserFile     string
	PasswordFile string
	Bucket       string
	PrefixPath   string
}

// NewProdObjectStore opens production's store behind the GET/HEAD guard. Its
// connection pool keeps one idle connection per object worker, so concurrent
// reads reuse connections instead of opening one per request.
func NewProdObjectStore(cfg ObjectConfig, ledger *Ledger) (*ObjectStore, error) {
	inner := http.DefaultTransport.(*http.Transport).Clone()
	inner.MaxIdleConnsPerHost = maxObjectWorkers
	transport := &guardedTransport{inner: inner, ledger: ledger, client: "minio", admit: MinioRouteGuard}
	return newObjectStore(cfg, transport)
}

// NewObjectStore opens a store (the lab) with the given transport.
func NewObjectStore(cfg ObjectConfig, transport http.RoundTripper) (*ObjectStore, error) {
	return newObjectStore(cfg, transport)
}

func newObjectStore(cfg ObjectConfig, transport http.RoundTripper) (*ObjectStore, error) {
	if cfg.Bucket == "" {
		return nil, errors.New("object store: a configured bucket is required (single-bucket layout)")
	}
	user, err := readSecretFile(cfg.UserFile)
	if err != nil {
		return nil, err
	}
	password, err := readSecretFile(cfg.PasswordFile)
	if err != nil {
		return nil, err
	}
	client, err := minio.New(cfg.Endpoint, &minio.Options{
		Creds:     credentials.NewStaticV4(user, password, ""),
		Secure:    false,
		Region:    objectRegion,
		Transport: transport,
	})
	if err != nil {
		return nil, err
	}
	return &ObjectStore{client: client, bucket: cfg.Bucket, prefix: cfg.PrefixPath}, nil
}

// Physical maps a logical (bucket, key) to the physical (bucket, path).
func (o *ObjectStore) Physical(bucket, key string) (string, string) {
	return physicalObject(o.bucket, o.prefix, bucket, key)
}

func physicalObject(configBucket, prefix, bucket, key string) (string, string) {
	if configBucket == "" {
		if prefix != "" {
			return bucket, prefix + "/" + key
		}
		return bucket, key
	}
	if prefix != "" {
		return configBucket, prefix + "/" + bucket + "/" + key
	}
	return configBucket, bucket + "/" + key
}

// Stat answers the object's size and whether it exists (StatObject, HEAD).
func (o *ObjectStore) Stat(ctx context.Context, bucket, key string) (int64, bool, error) {
	pb, pk := o.Physical(bucket, key)
	info, err := o.client.StatObject(ctx, pb, pk, minio.StatObjectOptions{})
	if err != nil {
		if resp := minio.ToErrorResponse(err); resp.Code == "NoSuchKey" || resp.StatusCode == http.StatusNotFound {
			return 0, false, nil
		}
		return 0, false, fmt.Errorf("stat %s/%s: %w", bucket, key, err)
	}
	return info.Size, true, nil
}

// Get reads the whole object (GetObject, GET).
func (o *ObjectStore) Get(ctx context.Context, bucket, key string) ([]byte, error) {
	pb, pk := o.Physical(bucket, key)
	obj, err := o.client.GetObject(ctx, pb, pk, minio.GetObjectOptions{})
	if err != nil {
		return nil, fmt.Errorf("get %s/%s: %w", bucket, key, err)
	}
	defer obj.Close()
	data, err := io.ReadAll(obj)
	if err != nil {
		return nil, fmt.Errorf("read %s/%s: %w", bucket, key, err)
	}
	return data, nil
}

// CopyTo streams the whole object into w (GetObject, GET) and answers the
// byte count, so an object is never held in memory whole.
func (o *ObjectStore) CopyTo(ctx context.Context, bucket, key string, w io.Writer) (int64, error) {
	pb, pk := o.Physical(bucket, key)
	obj, err := o.client.GetObject(ctx, pb, pk, minio.GetObjectOptions{})
	if err != nil {
		return 0, fmt.Errorf("get %s/%s: %w", bucket, key, err)
	}
	defer obj.Close()
	n, err := io.Copy(w, obj)
	if err != nil {
		return n, fmt.Errorf("read %s/%s: %w", bucket, key, err)
	}
	return n, nil
}

// Put writes the object (the lab).
func (o *ObjectStore) Put(ctx context.Context, bucket, key string, data []byte) error {
	pb, pk := o.Physical(bucket, key)
	_, err := o.client.PutObject(ctx, pb, pk, bytes.NewReader(data), int64(len(data)), minio.PutObjectOptions{})
	if err != nil {
		return fmt.Errorf("put %s/%s: %w", bucket, key, err)
	}
	return nil
}

// Remove deletes the object (the lab, rollback).
func (o *ObjectStore) Remove(ctx context.Context, bucket, key string) error {
	pb, pk := o.Physical(bucket, key)
	if err := o.client.RemoveObject(ctx, pb, pk, minio.RemoveObjectOptions{}); err != nil {
		return fmt.Errorf("remove %s/%s: %w", bucket, key, err)
	}
	return nil
}

// ListKeys lists the logical keys under a logical bucket (the lab's absence
// check).
func (o *ObjectStore) ListKeys(ctx context.Context, bucket string) ([]string, error) {
	pb, pk := o.Physical(bucket, "")
	var keys []string
	for info := range o.client.ListObjects(ctx, pb, minio.ListObjectsOptions{Prefix: pk, Recursive: true}) {
		if info.Err != nil {
			return nil, fmt.Errorf("list %s: %w", bucket, info.Err)
		}
		keys = append(keys, strings.TrimPrefix(info.Key, pk))
	}
	return keys, nil
}
