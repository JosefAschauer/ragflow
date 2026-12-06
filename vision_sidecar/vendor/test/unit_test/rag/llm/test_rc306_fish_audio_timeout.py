#
#  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
#
#  Licensed under the Apache License, Version 2.0 (the "License");
#  you may not use this file except in compliance with the License.
#  You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
#  Unless required by applicable law or agreed to in writing, software
#  distributed under the License is distributed on an "AS IS" BASIS,
#  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
#  See the License for the specific language governing permissions and
#  limitations under the License.
#
"""RC-306: the Fish Audio TTS stream has a connect + per-read timeout, not ``timeout=None``.

A provider that stalls fails within the bound instead of holding the worker thread and the connection forever; a
provider that keeps sending audio is never cut, however long the whole stream takes. A real local HTTP server serves
the stream: the stall cells end the stall after ``_STALL_S`` and close the connection, so an unbounded client finishes
without an error there (the pin fails) instead of hanging the run.
Record: docs/develop/audits/prodbug_round4_20261025/rc306_fish_audio_timeout_20261128.md.
"""

import json
import socket
import threading
import time

import httpx
import pytest

from rag.llm.tts_model import FishAudioTTS
from rag.utils import tts_cache

pytestmark = pytest.mark.p1

_BOUND_S = 0.5
_STALL_S = 3.0


class _Server:
    """One-connection HTTP/1.1 server. ``script`` is a list of ("send", bytes) / ("sleep", seconds) steps that run
    after the request is read; a "head" step sends the 200 header for a chunked body."""

    def __init__(self, script):
        self.script = script
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(1)
        self.url = f"http://127.0.0.1:{self.sock.getsockname()[1]}/v1/tts"
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self):
        conn, _ = self.sock.accept()
        try:
            data = b""
            while b"\r\n\r\n" not in data:
                more = conn.recv(65536)
                if not more:
                    return  # the client closed before finishing its request
                data += more
            head, body = data.split(b"\r\n\r\n", 1)
            length = 0
            for line in head.split(b"\r\n")[1:]:
                name, _, value = line.partition(b":")
                if name.strip().lower() == b"content-length":
                    length = int(value.strip())
            while len(body) < length:
                more = conn.recv(65536)
                if not more:
                    return
                body += more
            for kind, arg in self.script:
                if kind == "head":
                    conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: audio/mpeg\r\nTransfer-Encoding: chunked\r\n\r\n")
                elif kind == "chunk":
                    conn.sendall(b"%x\r\n%s\r\n" % (len(arg), arg))
                elif kind == "end":
                    conn.sendall(b"0\r\n\r\n")
                elif kind == "sleep":
                    time.sleep(arg)
        except OSError:
            pass  # the client gave up (timeout) and closed the socket
        finally:
            conn.close()
            self.sock.close()


def _mdl(url, bound=_BOUND_S):
    mdl = FishAudioTTS(key=json.dumps({"fish_audio_ak": "ak", "fish_audio_refid": "ref"}), model_name="fish", base_url=url)
    mdl._STREAM_TIMEOUT = bound
    return mdl


def _drain(mdl):
    got = []
    started = time.monotonic()
    try:
        for item in mdl.tts("Hello there."):
            got.append(item)  # noqa: PERF402 - keeps the chunks received before a timeout raises
    except Exception as exc:  # noqa: BLE001 - the pin inspects the exception class
        return got, exc, time.monotonic() - started
    return got, None, time.monotonic() - started


def test_default_bound_is_finite_sixty_seconds():
    assert FishAudioTTS._STREAM_TIMEOUT == 60


def test_stall_mid_stream_fails_within_the_bound():
    server = _Server([("head", None), ("chunk", b"aud1"), ("sleep", _STALL_S), ("chunk", b"aud2"), ("end", None)])
    got, exc, elapsed = _drain(_mdl(server.url))
    assert isinstance(exc, httpx.ReadTimeout), exc
    assert got == [b"aud1"]
    assert elapsed < _STALL_S


def test_stall_before_the_response_head_fails_within_the_bound():
    server = _Server([("sleep", _STALL_S), ("head", None), ("chunk", b"aud1"), ("end", None)])
    got, exc, elapsed = _drain(_mdl(server.url))
    assert isinstance(exc, httpx.ReadTimeout), exc
    assert got == []
    assert elapsed < _STALL_S


def test_steady_stream_longer_than_the_bound_is_not_cut():
    gap = _BOUND_S * 0.2
    script = [("head", None)]
    for i in range(15):  # total ~15 * gap = 3x the bound; each gap is a fifth of the bound (slack for a loaded runner)
        script += [("chunk", b"aud%d" % i), ("sleep", gap)]
    script.append(("end", None))
    server = _Server(script)
    got, exc, elapsed = _drain(_mdl(server.url))
    assert exc is None, exc
    assert got[:-1] == [b"aud%d" % i for i in range(15)]
    assert isinstance(got[-1], int)  # the token-count sentinel
    assert elapsed > _BOUND_S


def test_answer_path_drops_the_audio_of_a_stalled_sentence(monkeypatch):
    monkeypatch.setattr(tts_cache, "_build_key", lambda *_: None)  # no Redis
    server = _Server([("head", None), ("chunk", b"aud1"), ("sleep", _STALL_S), ("end", None)])
    started = time.monotonic()
    assert tts_cache.synthesize_with_cache(_mdl(server.url), "Hello there.") is None
    assert time.monotonic() - started < _STALL_S
