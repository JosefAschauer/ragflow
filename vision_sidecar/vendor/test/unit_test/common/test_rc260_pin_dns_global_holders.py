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
"""RC-260: ``pin_dns_global`` gives each holder its own pin.

Before, the pin was one ``hostname -> ip`` slot: a second holder overwrote it and
the first holder to leave removed it, so the other holder's connection fell back
to a fresh DNS lookup (the rebinding window the pin closes).

The cells drive the real resolver patch; the unpinned fallback is stubbed, so no
cell does a real DNS lookup.
"""

import socket
import threading

import pytest

from common import ssrf_guard

pytestmark = pytest.mark.p2

HOST = "rc260.example.test"
IP_A = "93.184.216.34"
IP_B = "93.184.216.35"
UNPINNED = "UNPINNED"


@pytest.fixture(autouse=True)
def stub_real_dns(monkeypatch):
    monkeypatch.setattr(ssrf_guard, "_orig_getaddrinfo", lambda host, port, *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (UNPINNED, port or 0))])
    assert ssrf_guard._global_dns_pins == {}
    yield
    assert ssrf_guard._global_dns_pins == {}  # every cell leaves the map empty


def _resolve(host=HOST):
    return ssrf_guard._getaddrinfo_with_pins(host, 443)[0][4][0]


def test_d1_single_holder_pins_then_clears():
    assert _resolve() == UNPINNED
    with ssrf_guard.pin_dns_global(HOST, IP_A):
        assert _resolve() == IP_A
    assert _resolve() == UNPINNED


def test_d2_first_holder_leaving_keeps_the_second_holders_pin():
    """The RC-260 cell: A in, B in, A out -> still pinned."""
    holder_a = ssrf_guard.pin_dns_global(HOST, IP_A)
    holder_b = ssrf_guard.pin_dns_global(HOST, IP_B)
    holder_a.__enter__()
    holder_b.__enter__()
    assert _resolve() == IP_B
    holder_a.__exit__(None, None, None)
    assert _resolve() == IP_B
    holder_b.__exit__(None, None, None)
    assert _resolve() == UNPINNED


def test_d3_second_holder_leaving_first_restores_the_first_holders_pin():
    holder_a = ssrf_guard.pin_dns_global(HOST, IP_A)
    holder_b = ssrf_guard.pin_dns_global(HOST, IP_B)
    holder_a.__enter__()
    holder_b.__enter__()
    holder_b.__exit__(None, None, None)
    assert _resolve() == IP_A
    holder_a.__exit__(None, None, None)
    assert _resolve() == UNPINNED


def test_d4_two_holders_with_the_same_address():
    holder_a = ssrf_guard.pin_dns_global(HOST, IP_A)
    holder_b = ssrf_guard.pin_dns_global(HOST, IP_A)
    holder_a.__enter__()
    holder_b.__enter__()
    holder_a.__exit__(None, None, None)
    assert _resolve() == IP_A
    holder_b.__exit__(None, None, None)
    assert _resolve() == UNPINNED


def test_d5_a_holder_leaving_on_an_exception_removes_only_its_own_pin():
    with ssrf_guard.pin_dns_global(HOST, IP_A):
        with pytest.raises(RuntimeError):
            with ssrf_guard.pin_dns_global(HOST, IP_B):
                raise RuntimeError("request failed")
        assert _resolve() == IP_A
    assert _resolve() == UNPINNED


def test_d6_a_worker_thread_still_resolves_pinned_after_another_holder_left():
    """Two real threads hold the pin; the first leaves while the second resolves in its own worker thread."""
    b_holding = threading.Event()
    a_left = threading.Event()
    seen = {}

    def holder_b():
        with ssrf_guard.pin_dns_global(HOST, IP_B):
            b_holding.set()
            assert a_left.wait(5)
            seen["b_after_a_left"] = _resolve()

    with ssrf_guard.pin_dns_global(HOST, IP_A):
        thread = threading.Thread(target=holder_b)
        thread.start()
        assert b_holding.wait(5)
    a_left.set()
    thread.join(5)
    assert not thread.is_alive()
    assert seen == {"b_after_a_left": IP_B}


def test_d7_other_hostnames_are_not_affected():
    with ssrf_guard.pin_dns_global(HOST, IP_A):
        assert _resolve("other.example.test") == UNPINNED


def test_d8_a_new_validation_during_a_live_pin_reads_the_pin(monkeypatch):
    """Documented behaviour, unchanged by RC-260: while any holder is live, a new request's
    ``assert_url_is_safe`` for that hostname resolves through the pin (the newest live holder's address), and
    still applies its own public-address check to it."""
    monkeypatch.setattr(socket, "getaddrinfo", ssrf_guard._getaddrinfo_with_pins)
    monkeypatch.delenv("ALLOW_ANY_HOST", raising=False)
    holder_a = ssrf_guard.pin_dns_global(HOST, IP_A)
    holder_b = ssrf_guard.pin_dns_global(HOST, IP_B)
    holder_a.__enter__()
    holder_b.__enter__()
    assert ssrf_guard.assert_url_is_safe(f"https://{HOST}/x") == (HOST, IP_B)
    holder_b.__exit__(None, None, None)
    assert ssrf_guard.assert_url_is_safe(f"https://{HOST}/x") == (HOST, IP_A)
    holder_a.__exit__(None, None, None)
    with pytest.raises(ValueError):  # the stubbed fallback answer is not an address
        ssrf_guard.assert_url_is_safe(f"https://{HOST}/x")


def test_d9_a_validation_through_a_live_pin_still_applies_the_public_address_check(monkeypatch):
    """A pin does not exempt a later validation: an address that is not public is still refused when it is read
    through a live pin."""
    monkeypatch.setattr(socket, "getaddrinfo", ssrf_guard._getaddrinfo_with_pins)
    monkeypatch.delenv("ALLOW_ANY_HOST", raising=False)
    with ssrf_guard.pin_dns_global(HOST, "10.0.0.5"):
        with pytest.raises(ValueError, match="non-public address"):
            ssrf_guard.assert_url_is_safe(f"https://{HOST}/x")
