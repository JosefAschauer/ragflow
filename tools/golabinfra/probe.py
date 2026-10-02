#!/usr/bin/env python3
"""Infrastructure-only lab readiness. See PROBES.md for the runtime contract."""
import argparse
from contextlib import contextmanager, redirect_stderr, redirect_stdout
import errno
import io
import ipaddress
import json
import logging
from pathlib import Path
import signal
import socket
import time
from typing import cast
import uuid


TIMEOUT = 3
LIMIT = 65536
PRODUCTION = ("172.18.0.11", 6333)
SERVICES = {"mysql": ("mysql-go", 3306), "minio": ("minio-go", 9000),
            "nats": ("nats-go", 4222), "kvrocks": ("kvrocks-go", 6379),
            "qdrant": ("qdrant-go", 6333)}


class ProbeError(Exception):
    """Only constant diagnostic codes may cross the output boundary."""


def require(condition):
    if not condition:
        raise ProbeError("unexpected_response")


@contextmanager
def deadline(seconds):
    """Linux/main-thread wall-clock cap, including DNS and trickle responses."""
    def expired(_signum, _frame):
        raise TimeoutError()

    started = time.monotonic()
    old_handler = signal.signal(signal.SIGALRM, expired)
    old_timer = signal.setitimer(signal.ITIMER_REAL, seconds)
    if old_timer[0] and old_timer[0] < seconds:
        signal.setitimer(signal.ITIMER_REAL, old_timer[0])
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, old_handler)
        if old_timer[0]:
            signal.setitimer(signal.ITIMER_REAL,
                             max(0.001, old_timer[0] - (time.monotonic() - started)))


def secret(directory, name):
    # Names are internal constants. Never inspect other files or root credentials.
    with (Path(directory) / name).open("rb") as handle:
        value = handle.read(4097)
    require(0 < len(value) <= 4096)
    value = value.rstrip(b"\r\n")
    require(bool(value) and b"\x00" not in value and b"\n" not in value and b"\r" not in value)
    return value.decode("utf-8")


def unique_name():
    return "golab-probe-" + uuid.uuid4().hex


def negative(target):
    # TCP connect only: never send protocol bytes or authenticate.
    try:
        connection = socket.create_connection(target, timeout=TIMEOUT)
    except OSError as exc:
        if isinstance(exc, TimeoutError) or exc.errno in {
                errno.ECONNREFUSED, errno.ENETUNREACH, errno.EHOSTUNREACH,
                errno.ETIMEDOUT, errno.EACCES}:
            return
        raise ProbeError("negative_check_failed") from None
    connection.close()
    raise ProbeError("isolation_failed")


def resolve_lab(denied):
    # Pin numeric addresses before loading credentials. Forbid every supplied
    # negative IP on every port, even if lab DNS unexpectedly points there.
    endpoints = {}
    for name, (host, port) in SERVICES.items():
        records = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)
        addresses = {record[4][0] for record in records}
        require(bool(addresses))
        if addresses & denied:
            raise ProbeError("isolation_failed")
        endpoints[name] = (sorted(addresses)[0], port)
    return endpoints


def sql_probe(address, directory):
    import pymysql
    connection = pymysql.connect(host=address[0], port=address[1], user="golab",
                                 password=secret(directory, "mysql-password"),
                                 database="ragflow_go_lab", connect_timeout=TIMEOUT,
                                 read_timeout=TIMEOUT, write_timeout=TIMEOUT,
                                 autocommit=True)
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            require(cursor.fetchone() == (1,))
    finally:
        connection.close()


def http_pool():
    import urllib3
    class BoundedPool(urllib3.PoolManager):
        def urlopen(self, method, url, **kwargs):
            preload = kwargs.pop("preload_content", True)
            kwargs.update(preload_content=False, redirect=False, retries=False)
            response = super().urlopen(method, url, **kwargs)
            if preload or response.status not in (200, 204, 206):
                try:
                    body = response.read(LIMIT + 1)
                    require(len(body) <= LIMIT)
                    # The default HTTPConnection.getresponse constructs HTTPResponse;
                    # PoolManager exposes its broader BaseHTTPResponse return type.
                    # Keep successful streaming responses untouched.
                    cast(urllib3.HTTPResponse, response)._body = body
                finally:
                    response.close()
                    response.release_conn()
            return response

    return BoundedPool(timeout=urllib3.Timeout(connect=TIMEOUT, read=TIMEOUT),
                       retries=False)


def health(pool, address, path):
    response = pool.request("GET", f"http://{address[0]}:{address[1]}{path}",
                            redirect=False, retries=False, preload_content=False)
    try:
        require(response.status == 200)
        require(len(response.read(LIMIT + 1)) <= LIMIT)
    finally:
        response.close()
        response.release_conn()


def minio_probe(address, directory):
    from minio import Minio
    pool = http_pool()
    bucket, obj = unique_name(), unique_name()
    payload = b"golab infrastructure readiness\n"
    client = Minio(f"{address[0]}:{address[1]}",
                   access_key=secret(directory, "minio-user"),
                   secret_key=secret(directory, "minio-password"), secure=False,
                   region="us-east-1", http_client=pool)
    created = False
    creation_attempted = False
    try:
        with deadline(15):
            health(pool, address, "/minio/health/ready")
            creation_attempted = True
            client.make_bucket(bucket)
            created = True
            client.put_object(bucket, obj, io.BytesIO(payload), len(payload),
                              num_parallel_uploads=1)
            response = client.get_object(bucket, obj)
            try:
                require(response.read(len(payload) + 1) == payload)
            finally:
                response.close()
                response.release_conn()
    finally:
        try:
            if created:
                # Exact generated names only; never list objects/buckets.
                failed = False
                try:
                    with deadline(5):
                        client.remove_object(bucket, obj)
                except Exception:
                    failed = True
                try:
                    with deadline(5):
                        client.remove_bucket(bucket)
                except Exception:
                    failed = True
                if failed:
                    raise ProbeError("cleanup_failed")
            elif creation_attempted:
                # A lost creation response cannot prove ownership. Do not delete
                # an unacknowledged bucket; fail explicitly for operator review.
                raise ProbeError("cleanup_unconfirmed")
        finally:
            pool.clear()


class Wire:
    """Bounded buffered reader; no makefile buffering or unbounded readline."""
    def __init__(self, connection):
        self.connection = connection
        self.buffer = bytearray()
        self.received = 0

    def fill(self):
        data = self.connection.recv(min(4096, LIMIT + 1 - self.received))
        self.received += len(data)
        require(bool(data) and self.received <= LIMIT)
        self.buffer.extend(data)

    def line(self):
        while b"\r\n" not in self.buffer:
            self.fill()
        index = self.buffer.index(b"\r\n")
        result = bytes(self.buffer[:index])
        del self.buffer[:index + 2]
        return result

    def exact(self, size):
        require(0 <= size <= LIMIT)
        while len(self.buffer) < size:
            self.fill()
        result = bytes(self.buffer[:size])
        del self.buffer[:size]
        return result

    def command(self, *arguments):
        parts = [arg if isinstance(arg, bytes) else str(arg).encode() for arg in arguments]
        message = b"*" + str(len(parts)).encode() + b"\r\n"
        for part in parts:
            message += b"$" + str(len(part)).encode() + b"\r\n" + part + b"\r\n"
        self.connection.sendall(message)
        line = self.line()
        if line.startswith(b"+"):
            return line[1:]
        if line.startswith(b":"):
            return int(line[1:])
        if line.startswith(b"$"):
            size = int(line[1:])
            if size == -1:
                return None
            result = self.exact(size)
            require(self.exact(2) == b"\r\n")
            return result
        raise ProbeError("unexpected_response")


def kvrocks_probe(address, directory):
    password = secret(directory, "kvrocks-password")
    key, payload = unique_name(), b"golab infrastructure readiness"
    with socket.create_connection(address, timeout=TIMEOUT) as connection:
        wire = Wire(connection)
        require(wire.command("AUTH", password) == b"OK")
        attempted = False
        try:
            with deadline(10):
                attempted = True
                # NX prevents overwriting even in the improbable UUID collision.
                result = wire.command("SET", key, payload, "EX", 30, "NX")
                if result is None:
                    attempted = False
                    raise ProbeError("name_collision")
                require(result == b"OK")
                require(wire.command("GET", key) == payload)
        finally:
            if attempted:
                # Reconnect after an ambiguous SET/read failure. No retry loop.
                try:
                    with deadline(8):
                        with socket.create_connection(address, timeout=TIMEOUT) as cleanup:
                            cleaner = Wire(cleanup)
                            require(cleaner.command("AUTH", password) == b"OK")
                            require(cleaner.command("DEL", key) in (0, 1))
                except Exception:
                    raise ProbeError("cleanup_failed") from None


def nats_probe(address):
    with socket.create_connection(address, timeout=TIMEOUT) as connection:
        wire = Wire(connection)
        info = wire.line()
        require(info.startswith(b"INFO "))
        require(isinstance(json.loads(info[5:]), dict))
        inbox = "_INBOX." + uuid.uuid4().hex
        connection.sendall(("CONNECT {\"verbose\":false,\"pedantic\":true}\r\n"
                            f"SUB {inbox} 1\r\nUNSUB 1 1\r\n"
                            f"PUB $JS.API.INFO {inbox} 2\r\n{{}}\r\nPING\r\n").encode())
        for _ in range(32):
            line = wire.line()
            if line == b"PING":
                connection.sendall(b"PONG\r\n")
            elif line in (b"PONG", b"+OK") or line.startswith(b"INFO "):
                continue
            elif line.startswith(b"MSG "):
                fields = line.split()
                require(len(fields) == 4 and fields[1] == inbox.encode() and fields[2] == b"1")
                payload = json.loads(wire.exact(int(fields[3])))
                require(wire.exact(2) == b"\r\n")
                require(isinstance(payload, dict) and "error" not in payload)
                require(payload.get("type") == "io.nats.jetstream.api.v1.account_info_response")
                return
            else:
                raise ProbeError("unexpected_response")
        raise ProbeError("unexpected_response")


def qdrant_probe(address):
    pool = http_pool()
    try:
        health(pool, address, "/healthz")
    finally:
        pool.clear()


def check(name, action, seconds=35):
    class Discard:
        def write(self, value):
            return len(value)

        def flush(self):
            pass

    previous_logging = logging.root.manager.disable
    try:
        logging.disable(logging.CRITICAL)
        with deadline(seconds), redirect_stdout(Discard()), redirect_stderr(Discard()):
            action()
        result = {"probe": name, "status": "passed"}
    except Exception as exc:
        # Never serialize exception messages, reprs, responses, addresses or paths.
        code = "failed"
        if isinstance(exc, ProbeError) and exc.args in [
                ("isolation_failed",), ("negative_check_failed",), ("cleanup_failed",),
                ("unexpected_response",), ("name_collision",), ("cleanup_unconfirmed",)]:
            code = exc.args[0]
        elif isinstance(exc, TimeoutError):
            code = "timeout"
        elif isinstance(exc, ImportError):
            code = "missing_dependency"
        result = {"probe": name, "status": "failed", "code": code}
    finally:
        logging.disable(previous_logging)
    print(json.dumps(result), flush=True)
    return result["status"] == "passed"


def parse_negative(value):
    host, separator, port = value.rpartition(":")
    if not separator or not ipaddress.ip_address(host).version == 4:
        raise ValueError()
    port = int(port)
    if not 1 <= port <= 65535:
        raise ValueError()
    return host, port


class QuietParser(argparse.ArgumentParser):
    def error(self, _message):
        self.exit(2, "invalid probe arguments; use --help\n")


def main(argv=None):
    parser = QuietParser(description=__doc__)
    parser.add_argument("--secrets-dir", default="/run/lab-secrets")
    parser.add_argument("--negative", action="append", default=[], metavar="IP:PORT")
    args = parser.parse_args(argv)
    try:
        targets = [PRODUCTION] + [parse_negative(value) for value in args.negative]
        require(len(targets) <= 17)
    except Exception:
        parser.error("")
    for index, target in enumerate(dict.fromkeys(targets)):
        if not check(f"isolation-{index}", lambda: negative(target), seconds=5):
            return 1
    endpoints = {}
    def resolve():
        endpoints.update(resolve_lab({target[0] for target in targets}))
    if not check("lab-dns", resolve, seconds=10):
        return 1
    actions = [("mysql", lambda: sql_probe(endpoints["mysql"], args.secrets_dir)),
               ("minio", lambda: minio_probe(endpoints["minio"], args.secrets_dir)),
               ("nats", lambda: nats_probe(endpoints["nats"])),
               ("kvrocks", lambda: kvrocks_probe(endpoints["kvrocks"], args.secrets_dir)),
               ("qdrant", lambda: qdrant_probe(endpoints["qdrant"]))]
    outcomes = [check(name, action) for name, action in actions]
    return 0 if all(outcomes) else 1


if __name__ == "__main__":
    raise SystemExit(main())
