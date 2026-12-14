import asyncio
import json
import threading
import time
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient


class _FakeAgent:
    """Stands in for AIAgent: emits the given tool calls, then answers."""

    calls: list[tuple[str, list[str]]] = []

    def __init__(self, **kwargs):
        pass

    def register_tool(self, name, func):
        pass

    def query(self, question, on_event=None):
        for name, args in self.calls:
            on_event("tool_call", {"name": name, "args": args})
            on_event("tool_result", {"name": name, "output": f"result {args[0]}"})
        return "done"


@pytest.fixture
def stream_tool_calls():
    """Return a function that streams a chat request whose agent makes `calls`.

    The function returns the deltas of all streamed chunks, in order.
    """
    import main

    def run(calls):
        _FakeAgent.calls = calls
        adapter = SimpleNamespace(
            _model_id="m", _base_url="http://x", _api_key=None, _tools=[]
        )
        original = main.get_agent
        with (
            patch("main.AIAgent", _FakeAgent),
            TestClient(main.app) as client,
        ):
            main.get_agent = lambda: adapter
            try:
                response = client.post(
                    "/chat/completions",
                    json={
                        "messages": [{"role": "user", "content": "hi"}],
                        "stream": True,
                    },
                )
            finally:
                main.get_agent = original
        chunks = [
            json.loads(line[len("data: ") :])
            for line in response.text.splitlines()
            if line.startswith("data: {")
        ]
        return [chunk["choices"][0]["delta"] for chunk in chunks]

    return run


def _tool_calls(deltas):
    return [tc for delta in deltas for tc in delta.get("tool_calls", [])]


def test_each_streamed_tool_call_gets_its_own_index_and_id(stream_tool_calls):
    tool_calls = _tool_calls(
        stream_tool_calls([("search_price", ["Nike"]), ("search_reviews", ["Nike"])])
    )

    assert [tc["index"] for tc in tool_calls] == [0, 1]
    ids = [tc["id"] for tc in tool_calls]
    assert all(ids), f"empty tool call id: {ids}"
    assert len(set(ids)) == 2
    assert [tc["function"]["name"] for tc in tool_calls] == [
        "search_price",
        "search_reviews",
    ]


def test_index_keeps_counting_across_many_calls(stream_tool_calls):
    calls = [("search_price", [brand]) for brand in ["A", "B", "C", "D"]]
    tool_calls = _tool_calls(stream_tool_calls(calls))
    assert [tc["index"] for tc in tool_calls] == [0, 1, 2, 3]
    assert len({tc["id"] for tc in tool_calls}) == 4


def test_stream_without_tool_calls_has_no_tool_call_chunks(stream_tool_calls):
    assert _tool_calls(stream_tool_calls([])) == []


def test_events_of_an_agent_that_finishes_at_once_are_not_lost(stream_tool_calls):
    # The worker can finish before the stream starts reading; its events must
    # still arrive. The race is timing-dependent, so repeat the request.
    for _ in range(30):
        tool_calls = _tool_calls(stream_tool_calls([("search_price", ["Nike"])]))
        assert [tc["function"]["name"] for tc in tool_calls] == ["search_price"]


def test_tool_result_carries_the_id_of_its_call(stream_tool_calls):
    # Two calls to the same tool: only the id tells the results apart.
    deltas = stream_tool_calls([("search_price", ["Nike"]), ("search_price", ["Puma"])])
    call_ids = {tc["function"]["arguments"]: tc["id"] for tc in _tool_calls(deltas)}
    results = {
        d["content"]: d["tool_call_id"] for d in deltas if d.get("role") == "tool"
    }

    assert len(set(call_ids.values())) == 2
    assert results == {
        "result Nike": call_ids['["Nike"]'],
        "result Puma": call_ids['["Puma"]'],
    }


class _SlowAgent(_FakeAgent):
    """Emits tool events from the worker thread while the stream is waiting."""

    def query(self, question, on_event=None):
        for brand in ["Nike", "Puma", "Asics"]:
            time.sleep(0.15)
            on_event("tool_call", {"name": "search_price", "args": [brand]})
            on_event("tool_result", {"name": "search_price", "output": brand})
        return "done"


def _stream_in_thread(agent_cls):
    """Stream one request in debug mode on a thread the test can abandon.

    Returns the body, or None when the stream did not finish within 10 seconds.
    """
    import main

    adapter = SimpleNamespace(
        _model_id="m", _base_url="http://x", _api_key=None, _tools=[]
    )

    async def collect():
        response = await main._handle_stream("hi", "m")
        return [chunk async for chunk in response.body_iterator]

    result = {}

    def run_stream():
        result["body"] = "".join(asyncio.run(collect(), debug=True))

    original = main.get_agent
    main.get_agent = lambda: adapter
    try:
        with patch("main.AIAgent", agent_cls):
            thread = threading.Thread(target=run_stream, daemon=True)
            thread.start()
            thread.join(timeout=10)
    finally:
        main.get_agent = original
    return result.get("body")


def test_events_from_worker_thread_reach_a_waiting_stream_in_debug_mode():
    # asyncio.Queue is not thread-safe. In debug mode a put from the worker
    # thread raises after waking the waiting get(), which leaves the stream
    # stuck forever.
    body = _stream_in_thread(_SlowAgent)

    assert body is not None, "stream hung waiting for a worker-thread event"
    assert '"error"' not in body
    assert body.count('"name": "search_price"') == 6
    assert '"content": "done"' in body
    assert body.endswith("data: [DONE]\n\n")


class _BrokenAgent(_FakeAgent):
    def __init__(self, **kwargs):
        raise ValueError("cannot build agent")


def test_stream_ends_with_an_error_when_the_agent_cannot_start():
    body = _stream_in_thread(_BrokenAgent)

    assert body is not None, "stream hung after the worker failed"
    assert body == (
        'data: {"error": {"message": "Internal server error", '
        '"type": "server_error"}}\n\n'
    )
