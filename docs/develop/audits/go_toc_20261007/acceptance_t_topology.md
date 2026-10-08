# Gate T acceptance: topology, L14 probes, cloud forwarder, bounds, purge tests - 2026-10-08

## Topology after this slice
- `ragflow-go-chat-stub-chat-stub-1` (image `ragflow-go-lab-app:local`, read-only, cap_drop ALL, no published port) on the new internal network
  `ragflow-go-lab_chat-stub` (172.24.0.0/16), address 172.24.0.2. Members: the stub, the ingestor (172.24.0.3), the oracle runner while it runs, the replay
  container while it runs. The api and admin are not on it.
- The ingestor networks: `ragflow-go-lab_qdrant-go-private`, `ragflow-go-lab_model-egress`, `ragflow-go-lab_chat-stub`.
- `chat_model: stub`, `chat_stub_url: http://172.24.0.2:18090/v1`. The forwarder service `chat-cloud-egress` (profile `cloud-chat`) is defined and not
  running (`docker ps` shows only `ragflow-go-egress-jina-egress-1`); `compose up -d --dry-run` of `compose.go-egress.yml` reports only the running Jina forwarder.
  No chat key is mounted anywhere. The stub transcripts show every chat request (31 / 32 / 11 oracle, the same on the lab, plus the live runs); there were no
  unscoped requests (`chat_stub.py ctl state`: `unscoped 0`).

## L14 / egress probes (`probe_topology.log`, `probe_control.log`)
Probe container on the ingestor's three networks, TCP connect only. Expected reachable: `model-egress:18080`, `chat-stub:18090`, `mysql-go:3306` (the ingestor's own lab
services): all REACHABLE. Blocked (221 targets, all blocked): every production container IP (16 on `rf_ragflow-network`) on 6333/3306/6379/9000/9380/8080/9200/5432, every
docker gateway on 6333/3306/6379/9000/8081/18080/18090/80/443, production hostnames. **Unexpected:** TCP 22 on the gateways 172.20.0.1, 172.23.0.1, 172.24.0.1 is reachable (host sshd on 0.0.0.0:22).
The control from the old topology (model-egress + lab only) reproduces it for 172.23.0.1:22, so it predates the stub; the Gate D probe list never tried port 22 on a gateway
(finding T-c-3, for the operator; no production service is involved).

## Bounds
Equal on both sides, see `acceptance_t_oracle.md` (600 s / 5 retries / 2.0 s, fork defaults; sidecar environment cleared at `canonical_bootstrap.py` `os.environ.clear()`).

## Vendored purge tests (A1-3)
`test_document_service_purge.py` against the oracle stack's throwaway MySQL (compose project ragflow-go-oracle, torn down after): **12 passed** (the 7 that failed offline included),
`purge_tests.log`.
