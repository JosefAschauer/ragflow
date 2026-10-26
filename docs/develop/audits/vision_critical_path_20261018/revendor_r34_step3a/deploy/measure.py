import sys
sys.path.insert(0, "/sidecar/vendor"); sys.path.insert(0, "/sidecar/vendor/scripts")
from common import settings
settings.init_settings()
assert settings.docStoreConn.url == "http://qdrant-go:6333" and (settings.MINIO or {}).get("host") == "minio-go:9000"
import backfill_vision_page_sizes as b
for img in sys.argv[1:]:
    print(img, b.image_size(settings.STORAGE_IMPL, img))
