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
"""Body keys the chat REST routes refuse (RC-258, invariant 260).

The chat routes forward the client's JSON body into ``dialog_service.async_chat`` as keyword arguments, and
``async_chat`` binds ``toolcall_session`` / ``tools`` from those keyword arguments. Only server code may bind tools,
so a body that carries either key is refused at the route, whatever its value (``null`` and empty included).
"""

CLIENT_REFUSED_CHAT_KEYS = ("tools", "toolcall_session")


def refused_client_chat_keys(req):
    """The refused keys present in a request body, in ``CLIENT_REFUSED_CHAT_KEYS`` order."""
    if not isinstance(req, dict):
        return []
    return [key for key in CLIENT_REFUSED_CHAT_KEYS if key in req]


def refused_client_chat_keys_message(keys):
    names = ", ".join(f"`{key}`" for key in keys)
    return f"{names} cannot be set in a chat request body; tools are bound by the server only."
