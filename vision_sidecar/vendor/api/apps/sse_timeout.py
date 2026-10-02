#
#  Copyright 2025 The InfiniFlow Authors. All Rights Reserved.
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
"""Exempt server-sent event streams from Quart's whole-response timeout.

Quart wraps the entirety of sending a response in
``asyncio.wait_for(self._send_response(...), timeout=RESPONSE_TIMEOUT)``
(``quart/asgi.py``). For an event stream that is a wall-clock cap on the whole
stream rather than an idle timeout, and it expires as
``except asyncio.TimeoutError: pass`` — the stream stops mid-answer with no
error, no log and no event the client can react to; the client sees only a
truncated chunked body. A long grounded answer therefore died silently at
exactly ``RESPONSE_TIMEOUT`` seconds, and the SSE keepalive could not prevent
it, because keepalives defeat IDLE timeouts and this is not one.

A stream has no meaningful total duration, so the cap is dropped per response
rather than raised globally: raising it only moves the cliff, while
non-streaming requests keep the guard that configuring it was meant to provide.
"""

EVENT_STREAM_MIMETYPE = "text/event-stream"


async def unbounded_event_streams(response):
    """Quart ``after_request`` hook: clear the response timeout for SSE.

    Registered once on the app rather than at each
    ``Response(..., mimetype="text/event-stream")`` site, so an endpoint added
    or rewritten later cannot quietly lose the exemption.
    """
    if (getattr(response, "mimetype", "") or "") == EVENT_STREAM_MIMETYPE:
        response.timeout = None
    return response
