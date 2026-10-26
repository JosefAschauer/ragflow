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
"""Invariant 177 (F-Q-13): only a structured 401 is a session failure.

The web client clears the session and redirects to login on HTTP 401 or
`code == 401`. A connector's credential error ("... (HTTP 401)"), a provider's
"unauthorized" body or a name containing "401" must reach the user as the error
it is, not log them out."""

import asyncio

import pytest
from quart import Quart
from werkzeug.exceptions import Unauthorized

from api.utils import api_utils
from common.constants import RetCode


def respond(exc):
    app = Quart(__name__)

    async def run():
        async with app.app_context():
            resp = api_utils.server_error_response(exc)
            return resp.status_code, await resp.get_json()

    return asyncio.run(run())


@pytest.mark.parametrize("exc", [
    RuntimeError("Invalid or expired Confluence credentials (HTTP 401)."),
    RuntimeError("upstream returned Unauthorized"),
    LookupError("Model 'bge-401f2c@x' not available"),
])
def test_a_message_mentioning_401_is_not_a_session_failure(exc):
    status, body = respond(exc)
    assert status != 401
    assert body["code"] == RetCode.EXCEPTION_ERROR
    assert str(exc) in body["message"]


def test_a_connector_credential_error_is_not_a_session_failure():
    from common.data_source.exceptions import CredentialExpiredError

    status, body = respond(CredentialExpiredError("Invalid or expired Confluence credentials (HTTP 401)."))
    assert status != 401
    assert body["code"] == RetCode.EXCEPTION_ERROR


def test_a_structured_401_is_still_unauthorized():
    status, body = respond(Unauthorized())
    assert status == 401
    assert body["code"] == RetCode.UNAUTHORIZED


def test_an_exception_carrying_code_401_is_unauthorized():
    class AuthError(Exception):
        code = 401

    status, body = respond(AuthError("token expired"))
    assert status == 401
    assert body["code"] == RetCode.UNAUTHORIZED
