"""Offline tests only: no dependency imports, real secrets, DNS or sockets."""
import contextlib
import io
import json
from pathlib import Path
import socket
import sys
import types
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).parent))
import probe


class FakeSocket:
    def __init__(self, data=b"", chunk=4096):
        self.data = data
        self.chunk = chunk
        self.sent = []
        self.closed = False

    def recv(self, size):
        result = self.data[:min(size, self.chunk)]
        self.data = self.data[len(result):]
        return result

    def sendall(self, data):
        self.sent.append(data)

    def close(self):
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.close()


class ProbeTests(unittest.TestCase):
    def test_negative_sends_nothing_and_refuses_success(self):
        sock = FakeSocket()
        with patch.object(socket, "create_connection", return_value=sock):
            with self.assertRaisesRegex(probe.ProbeError, "isolation_failed"):
                probe.negative(probe.PRODUCTION)
        self.assertEqual(sock.sent, [])
        self.assertTrue(sock.closed)

    def test_negative_accepts_only_network_denial(self):
        for error in [TimeoutError(), ConnectionRefusedError(111, "sensitive")]:
            with patch.object(socket, "create_connection", side_effect=error):
                probe.negative(probe.PRODUCTION)
        with patch.object(socket, "create_connection", side_effect=OSError("sensitive")):
            with self.assertRaises(probe.ProbeError):
                probe.negative(probe.PRODUCTION)

    def test_isolation_failure_prevents_dns_and_credentials(self):
        with patch.object(probe, "negative", side_effect=probe.ProbeError("isolation_failed")), \
                patch.object(probe, "resolve_lab") as dns, \
                patch.object(probe, "secret") as read, \
                contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(probe.main([]), 1)
        dns.assert_not_called()
        read.assert_not_called()
        self.assertEqual(json.loads(output.getvalue())["code"], "isolation_failed")

    def test_lab_dns_cannot_alias_negative_ip(self):
        records = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("172.18.0.11", 3306))]
        with patch.object(socket, "getaddrinfo", return_value=records):
            with self.assertRaisesRegex(probe.ProbeError, "isolation_failed"):
                probe.resolve_lab({"172.18.0.11"})

    def test_output_sanitizes_exceptions_and_bad_arguments(self):
        for error in [RuntimeError("TOPSECRET"), probe.ProbeError("TOPSECRET"),
                      ImportError("TOPSECRET"), TimeoutError("TOPSECRET")]:
            with contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertFalse(probe.check("mysql", MagicMock(side_effect=error)))
            self.assertNotIn("TOPSECRET", output.getvalue())
        with contextlib.redirect_stderr(io.StringIO()) as output:
            with self.assertRaises(SystemExit):
                probe.main(["--negative", "TOPSECRET"])
        self.assertNotIn("TOPSECRET", output.getvalue())

    def test_dependency_prints_are_discarded_without_buffering(self):
        def noisy():
            print("TOPSECRET")
            print("TOPSECRET", file=sys.stderr)
            probe.logging.warning("TOPSECRET")
        with contextlib.redirect_stdout(io.StringIO()) as output, \
                contextlib.redirect_stderr(io.StringIO()) as errors:
            self.assertTrue(probe.check("mysql", noisy))
        self.assertNotIn("TOPSECRET", output.getvalue() + errors.getvalue())

    def test_http_pool_bounds_sdk_preload_and_disables_redirects(self):
        response = MagicMock()
        response.status = 200
        response.read.return_value = b"ok"
        class BasePool:
            def __init__(self, **kwargs):
                self.options = kwargs

            def urlopen(self, _method, _url, **kwargs):
                self.request_options = kwargs
                return response
        module = types.SimpleNamespace(PoolManager=BasePool, Timeout=MagicMock(),
                                       HTTPResponse=type(response))
        with patch.dict(sys.modules, {"urllib3": module}):
            pool = probe.http_pool()
            assert isinstance(pool, BasePool)
            self.assertIs(pool.urlopen("GET", "http://fake"), response)
            self.assertEqual(response._body, b"ok")
            self.assertFalse(pool.request_options["redirect"])
            self.assertFalse(pool.request_options["retries"])
            response.read.assert_called_once_with(probe.LIMIT + 1)
            response.read.return_value = b"x" * (probe.LIMIT + 1)
            with self.assertRaises(probe.ProbeError):
                pool.urlopen("GET", "http://fake")

    def test_wall_deadline_interrupts_blocking_operation(self):
        with self.assertRaises(TimeoutError), probe.deadline(0.01):
            # signal.pause is local: no network or filesystem activity.
            probe.signal.pause()

    def test_sql_exact_identity_query_and_close(self):
        client = MagicMock()
        connection = client.connect.return_value
        cursor = connection.cursor.return_value.__enter__.return_value
        cursor.fetchone.return_value = (1,)
        with patch.dict(sys.modules, {"pymysql": client}), \
                patch.object(probe, "secret", return_value="fake") as read:
            probe.sql_probe(("192.0.2.1", 3306), "/fake")
        cursor.execute.assert_called_once_with("SELECT 1")
        kwargs = client.connect.call_args.kwargs
        self.assertEqual((kwargs["user"], kwargs["database"]), ("golab", "ragflow_go_lab"))
        for key in ("connect_timeout", "read_timeout", "write_timeout"):
            self.assertEqual(kwargs[key], 3)
        read.assert_called_once_with("/fake", "mysql-password")
        connection.close.assert_called_once()

    def minio_fixture(self):
        client = MagicMock()
        client.get_object.return_value.read.return_value = b"golab infrastructure readiness\n"
        module = types.SimpleNamespace(Minio=MagicMock(return_value=client))
        return client, module

    def test_minio_roundtrip_and_exact_cleanup(self):
        client, module = self.minio_fixture()
        pool = MagicMock()
        names = ["golab-probe-" + "a" * 32, "golab-probe-" + "b" * 32]
        with patch.dict(sys.modules, {"minio": module}), \
                patch.object(probe, "secret", return_value="fake"), \
                patch.object(probe, "http_pool", return_value=pool), \
                patch.object(probe, "health") as health, \
                patch.object(probe, "unique_name", side_effect=names):
            probe.minio_probe(("192.0.2.2", 9000), "/fake")
        health.assert_called_once_with(pool, ("192.0.2.2", 9000), "/minio/health/ready")
        client.make_bucket.assert_called_once_with(names[0])
        self.assertEqual(client.put_object.call_args.args[:2], tuple(names))
        client.remove_object.assert_called_once_with(*names)
        client.remove_bucket.assert_called_once_with(names[0])
        client.get_object.return_value.close.assert_called_once()
        pool.clear.assert_called_once()

    def test_minio_cleanup_failure_is_failure_and_bucket_cleanup_still_attempted(self):
        client, module = self.minio_fixture()
        client.remove_object.side_effect = RuntimeError("TOPSECRET")
        with patch.dict(sys.modules, {"minio": module}), \
                patch.object(probe, "secret", return_value="fake"), \
                patch.object(probe, "http_pool"), patch.object(probe, "health"):
            with self.assertRaisesRegex(probe.ProbeError, "cleanup_failed"):
                probe.minio_probe(("192.0.2.2", 9000), "/fake")
        client.remove_bucket.assert_called_once()

    def test_minio_failed_read_cleans_up_and_unconfirmed_create_does_not_delete(self):
        for creation_failure in (False, True):
            client, module = self.minio_fixture()
            if creation_failure:
                client.make_bucket.side_effect = TimeoutError()
            else:
                client.get_object.side_effect = TimeoutError()
            with patch.dict(sys.modules, {"minio": module}), \
                    patch.object(probe, "secret", return_value="fake"), \
                    patch.object(probe, "http_pool"), patch.object(probe, "health"):
                with self.assertRaises(Exception):
                    probe.minio_probe(("192.0.2.2", 9000), "/fake")
            self.assertEqual(client.remove_bucket.call_count, 0 if creation_failure else 1)

    def test_health_readonly_bounded_no_redirect_retry(self):
        pool = MagicMock()
        pool.request.return_value.status = 200
        pool.request.return_value.read.return_value = b"ok"
        probe.health(pool, ("192.0.2.1", 6333), "/healthz")
        self.assertEqual(pool.request.call_args.args, ("GET", "http://192.0.2.1:6333/healthz"))
        self.assertFalse(pool.request.call_args.kwargs["redirect"])
        self.assertFalse(pool.request.call_args.kwargs["retries"])
        pool.request.return_value.read.assert_called_once_with(probe.LIMIT + 1)
        pool.request.return_value.close.assert_called_once()

    def test_resp_fragmented_and_bounded(self):
        wire = probe.Wire(FakeSocket(b"$3\r\nabc\r\n", chunk=1))
        self.assertEqual(wire.command("GET", "golab-probe-test"), b"abc")
        for data in (b"$999999\r\n", b"-ERR TOPSECRET\r\n", b"x" * (probe.LIMIT + 1)):
            with self.assertRaises(probe.ProbeError):
                probe.Wire(FakeSocket(data)).command("GET", "golab-probe-test")

    def test_kvrocks_auth_nx_ttl_get_and_exact_delete(self):
        payload = b"golab infrastructure readiness"
        primary = FakeSocket(b"+OK\r\n+OK\r\n$" + str(len(payload)).encode() + b"\r\n" + payload + b"\r\n")
        cleanup = FakeSocket(b"+OK\r\n:1\r\n")
        with patch.object(probe, "secret", return_value="fake"), \
                patch.object(probe, "unique_name", return_value="golab-probe-test"), \
                patch.object(socket, "create_connection", side_effect=[primary, cleanup]):
            probe.kvrocks_probe(("192.0.2.3", 6379), "/fake")
        self.assertIn(b"$2\r\nEX\r\n$2\r\n30\r\n$2\r\nNX\r\n", primary.sent[1])
        self.assertIn(b"golab-probe-test", cleanup.sent[1])
        self.assertIn(b"DEL", cleanup.sent[1])

    def test_kvrocks_collision_is_not_read_or_deleted(self):
        primary = FakeSocket(b"+OK\r\n$-1\r\n")
        with patch.object(probe, "secret", return_value="fake"), \
                patch.object(socket, "create_connection", return_value=primary) as connect:
            with self.assertRaisesRegex(probe.ProbeError, "name_collision"):
                probe.kvrocks_probe(("192.0.2.3", 6379), "/fake")
        self.assertEqual(len(primary.sent), 2)
        self.assertEqual(connect.call_count, 1)

    def test_kvrocks_failed_read_and_cleanup_are_reported(self):
        primary = FakeSocket(b"+OK\r\n+OK\r\n-ERR TOPSECRET\r\n")
        with patch.object(probe, "secret", return_value="fake"), \
                patch.object(socket, "create_connection", side_effect=[primary, TimeoutError()]):
            with self.assertRaisesRegex(probe.ProbeError, "cleanup_failed"):
                probe.kvrocks_probe(("192.0.2.3", 6379), "/fake")

    def test_nats_account_info_without_stream_mutation(self):
        payload = json.dumps({"type": "io.nats.jetstream.api.v1.account_info_response"}).encode()
        inbox = "_INBOX." + "a" * 32
        data = b"INFO {}\r\nPING\r\nPONG\r\nMSG " + inbox.encode() + b" 1 " + str(len(payload)).encode() + b"\r\n" + payload + b"\r\n"
        sock = FakeSocket(data, chunk=1)
        with patch.object(socket, "create_connection", return_value=sock), \
                patch.object(probe.uuid, "uuid4", return_value=types.SimpleNamespace(hex="a" * 32)):
            probe.nats_probe(("192.0.2.4", 4222))
        self.assertIn(b"$JS.API.INFO", sock.sent[0])
        self.assertNotIn(b"STREAM", b"".join(sock.sent))
        self.assertIn(b"PONG\r\n", sock.sent)

    def test_nats_error_and_oversized_frames_fail(self):
        for data in (b"INFO {}\r\n-ERR TOPSECRET\r\n", b"x" * (probe.LIMIT + 1)):
            with patch.object(socket, "create_connection", return_value=FakeSocket(data)):
                with self.assertRaises(probe.ProbeError):
                    probe.nats_probe(("192.0.2.4", 4222))

    def test_secret_reads_only_bounded_named_mock_file(self):
        fake = MagicMock()
        fake.__enter__.return_value.read.return_value = b"fake\n"
        with patch.object(Path, "open", return_value=fake) as opened:
            self.assertEqual(probe.secret("/fake", "mysql-password"), "fake")
        opened.assert_called_once_with("rb")
        fake.__enter__.return_value.read.assert_called_once_with(4097)

    def test_main_runs_all_services_and_includes_default_negative(self):
        endpoints = {name: ("192.0.2.1", port) for name, (_, port) in probe.SERVICES.items()}
        with patch.object(probe, "negative") as negative, \
                patch.object(probe, "resolve_lab", return_value=endpoints), \
                patch.object(probe, "sql_probe"), patch.object(probe, "minio_probe"), \
                patch.object(probe, "nats_probe"), patch.object(probe, "kvrocks_probe"), \
                patch.object(probe, "qdrant_probe"), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(probe.main(["--negative", "192.0.2.9:9000"]), 0)
        self.assertEqual(negative.call_args_list[0].args[0], probe.PRODUCTION)
        self.assertEqual(len(output.getvalue().splitlines()), 8)


if __name__ == "__main__":
    unittest.main()
