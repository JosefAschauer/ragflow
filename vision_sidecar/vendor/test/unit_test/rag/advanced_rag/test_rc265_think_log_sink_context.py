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
"""RC-265: the think-log sink lives only in the producing task's context.

Before, the sink was set in the stream consumer's context and reset by token in
the generator's ``finally``. A close from another task reset the token in a
foreign context, the ValueError was swallowed, and the sink stayed installed.
"""

import asyncio
import logging

import pytest

from rag.advanced_rag import think_log

pytestmark = pytest.mark.p2

_LOGGER = "rag.advanced_rag.rc265_probe"


@pytest.fixture
def scoped_logger():
    think_log.install_think_log_handler()
    logger = logging.getLogger(_LOGGER)
    previous = logger.level
    logger.setLevel(logging.INFO)
    yield logger
    logger.setLevel(previous)


def test_t1_t2_sink_is_active_in_the_returned_context_only(scoped_logger):
    received = []

    async def scenario():
        async def producer():
            scoped_logger.info("[Stage] from the producer")

        ctx = think_log.context_with_think_log_sink(received.append)
        scoped_logger.info("[Stage] from the caller before")
        await asyncio.create_task(producer(), context=ctx)
        scoped_logger.info("[Stage] from the caller after")
        return think_log._think_log_sink.get()

    assert asyncio.run(scenario()) is None
    assert received == ["<br>[Stage] from the producer"]


def test_t4_two_producers_stay_isolated(scoped_logger):
    first, second = [], []

    async def scenario():
        async def producer(tag):
            await asyncio.sleep(0)
            scoped_logger.info("[Stage] %s", tag)

        one = asyncio.create_task(producer("one"), context=think_log.context_with_think_log_sink(first.append))
        two = asyncio.create_task(producer("two"), context=think_log.context_with_think_log_sink(second.append))
        await asyncio.gather(one, two)

    asyncio.run(scenario())
    assert first == ["<br>[Stage] one"]
    assert second == ["<br>[Stage] two"]


def test_t5_a_task_started_by_the_caller_afterwards_has_no_sink(scoped_logger):
    received = []

    async def scenario():
        async def producer():
            scoped_logger.info("[Stage] produced")

        await asyncio.create_task(producer(), context=think_log.context_with_think_log_sink(received.append))

        async def later():
            scoped_logger.info("[Stage] later")
            return think_log._think_log_sink.get()

        return await asyncio.create_task(later())

    assert asyncio.run(scenario()) is None
    assert received == ["<br>[Stage] produced"]


def test_the_token_api_is_gone():
    """No token-based activation is left to reset in a foreign context."""
    assert not hasattr(think_log, "set_think_log_sink")
    assert not hasattr(think_log, "reset_think_log_sink")
