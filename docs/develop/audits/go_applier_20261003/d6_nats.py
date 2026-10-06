"""Gate D6 audit: JetStream consumer state of RAGFLOW_TASKS (plan v3.1, B8).

Core NATS protocol, standard library only; runs in a container on the internal
lab network (nats-go:4222 has no monitoring listener). Prints one line per
consumer: name, pending, ack-pending, redelivered, delivered.
"""
import json
import socket


def request(sock, subject, payload=b"{}"):
    sock.sendall(b"SUB _INBOX.d6 1\r\n" + f"PUB {subject} _INBOX.d6 {len(payload)}\r\n".encode() + payload + b"\r\n")
    buf = b""
    while True:
        buf += sock.recv(65536)
        while buf.startswith(b"PING\r\n") or buf.startswith(b"+OK\r\n") or buf.startswith(b"INFO "):
            if buf.startswith(b"PING\r\n"):
                sock.sendall(b"PONG\r\n")
            buf = buf.split(b"\r\n", 1)[1] if b"\r\n" in buf else b""
        if buf.startswith(b"MSG ") and b"\r\n" in buf:
            header, rest = buf.split(b"\r\n", 1)
            size = int(header.split()[-1])
            if len(rest) >= size:
                return json.loads(rest[:size])
        if buf.startswith(b"-ERR"):
            raise RuntimeError(buf.decode(errors="replace"))


with socket.create_connection(("nats-go", 4222), timeout=10) as sock:
    sock.recv(4096)  # INFO
    sock.sendall(b'CONNECT {"verbose":false,"pedantic":false,"name":"d6-audit"}\r\n')
    reply = request(sock, "$JS.API.CONSUMER.LIST.RAGFLOW_TASKS")
    for c in reply.get("consumers", []):
        print(json.dumps({"name": c["name"], "pending": c.get("num_pending"), "ack_pending": c.get("num_ack_pending"),
                          "redelivered": c.get("num_redelivered"), "delivered": c.get("delivered", {}).get("consumer_seq")}))
    if "error" in reply:
        print(json.dumps(reply["error"]))
