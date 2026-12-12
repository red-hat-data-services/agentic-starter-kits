"""Offline checks that the Langflow flow JSON matches the golden queries.

These read flows/outdoor-activity-agent.json only; no agent, model or
network is needed. They live beside the live behavioral tests because they
check the flow those tests drive against the same golden queries.
"""

from __future__ import annotations

import ast
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from conftest import load_golden
from langflow_tool_runtime import FakeRequests, run_tool

pytestmark = [pytest.mark.langflow_tool_calling, pytest.mark.unit]

FLOW_PATH = (
    Path(__file__).resolve().parents[2] / "flows" / "outdoor-activity-agent.json"
)


def _nodes() -> list[dict[str, Any]]:
    """Return the node list of the parsed flow."""
    flow = json.loads(FLOW_PATH.read_text(encoding="utf-8"))
    return flow.get("data", flow)["nodes"]


def _tools() -> dict[str, dict[str, Any]]:
    """Map each tool name to its tools_metadata entry and node template."""
    tools: dict[str, dict[str, Any]] = {}
    for node in _nodes():
        template = node["data"].get("node", {}).get("template", {})
        for meta in template.get("tools_metadata", {}).get("value") or []:
            tools[meta["name"]] = {"meta": meta, "template": template}
    return tools


def _input_kwargs(code: str, input_name: str) -> dict[str, Any]:
    """Return the literal keyword args of the component input named input_name."""
    for call in ast.walk(ast.parse(code)):
        if not isinstance(call, ast.Call):
            continue
        kwargs = {k.arg: k.value for k in call.keywords if k.arg}
        name = kwargs.get("name")
        if isinstance(name, ast.Constant) and name.value == input_name:
            return {k: ast.literal_eval(v) for k, v in kwargs.items()}
    raise AssertionError(f"input {input_name!r} not found in component code")


def test_golden_tools_exist_in_flow() -> None:
    """Every tool a golden query expects must be a tool the flow exposes."""
    flow_tools = set(_tools())
    expected = {t for q in load_golden() for t in q.get("expected_tools", [])}
    assert expected, "golden queries name no tools"
    assert expected <= flow_tools, (
        f"golden tools missing from flow: {expected - flow_tools}"
    )


@pytest.mark.parametrize("arg", ["state_code", "query"])
def test_search_parks_args_are_model_chosen_with_no_hidden_filter(arg: str) -> None:
    """search_parks arguments must be tool arguments with empty defaults.

    A fixed state_code of "CO" sent every search to Colorado, so
    "Find national parks in Utah" came back with Colorado parks. A query
    default of "hiking" silently filtered state-only searches to hiking.
    The default lives in three places (template, component code, tool
    metadata) and all three must agree.
    """
    search = _tools()["search_parks"]
    field = search["template"][arg]
    code_input = _input_kwargs(search["template"]["code"]["value"], arg)
    meta_arg = search["meta"]["args"].get(arg)

    assert field.get("tool_mode") is True, f"template {arg} must be in tool mode"
    assert field.get("value") == "", (
        f"template {arg} defaults to {field.get('value')!r}"
    )
    assert code_input.get("tool_mode") is True, (
        f"component code {arg} must be in tool mode"
    )
    assert code_input.get("value", "") == "", (
        f"code {arg} defaults to {code_input.get('value')!r}"
    )
    assert meta_arg is not None, f"tools_metadata must list {arg}"
    assert meta_arg.get("default", "") == "", (
        f"tools_metadata {arg} defaults to {meta_arg.get('default')!r}"
    )


def test_search_parks_code_hash_matches_code() -> None:
    """Langflow stores sha256(code)[:12]; a stale hash marks the node as edited."""
    for node in _nodes():
        if node["data"].get("type") != "NPSSearchParksComponent":
            continue
        node_data = node["data"]["node"]
        code = node_data["template"]["code"]["value"]
        expected = hashlib.sha256(code.encode()).hexdigest()[:12]
        assert node_data["metadata"]["code_hash"] == expected
        return
    raise AssertionError("NPSSearchParksComponent node not found")


def test_prompt_resolves_unknown_park_code_before_alerts() -> None:
    """get_alerts with a guessed code returns another park's alerts or none.

    The alerts-only rule must send the model to NPS Search Parks for the
    code unless it is certain of it, including when a code the user gave
    belongs to a different park than the one they named. This guards the instruction text only;
    whether the model follows it needs a live run.
    """
    prompts = [
        node["data"]["node"]["template"]["system_prompt"]["value"]
        for node in _nodes()
        if "system_prompt" in node["data"].get("node", {}).get("template", {})
    ]
    assert len(prompts) == 1, f"expected one agent prompt, found {len(prompts)}"
    assert "If you are not certain of the code" in prompts[0]
    assert "call NPS Search Parks first to get the code" in prompts[0]
    # A user's code for another park (Yellowstone with yose) must be checked too.
    assert "the code and the park name disagree" in prompts[0]


def _search_parks(monkeypatch: pytest.MonkeyPatch, **values: Any) -> tuple:
    """Run search_parks offline; return its data and the recorded requests."""
    fake = FakeRequests()
    code = _tools()["search_parks"]["template"]["code"]["value"]
    return run_tool(monkeypatch, code, "search_parks", fake, **values), fake.calls


@pytest.mark.parametrize(
    ("state_code", "expected"),
    [
        ("UT", "UT"),
        (" ut ", "UT"),
        ("Utah", "UT"),
        ("new mexico", "NM"),
        ("UTAH", "UT"),
        ("Utah, AZ", "UT,AZ"),
    ],
)
def test_search_parks_sends_two_letter_state_code(
    monkeypatch: pytest.MonkeyPatch, state_code: str, expected: str
) -> None:
    """The model may pass a state name; NPS matches only two-letter codes."""
    _, calls = _search_parks(monkeypatch, state_code=state_code)
    assert len(calls) == 1
    assert calls[0]["params"]["stateCode"] == expected


@pytest.mark.parametrize("state_code", ["XX", "Atlantis", "Colorado Springs", "U"])
def test_search_parks_rejects_unknown_state_without_calling_api(
    monkeypatch: pytest.MonkeyPatch, state_code: str
) -> None:
    """An unknown state returns an error the model can act on, not a bad query."""
    result, calls = _search_parks(monkeypatch, state_code=state_code)
    assert calls == []
    assert "two-letter" in result["error"]
    assert state_code in result["error"]


@pytest.mark.parametrize("value", [None, "", "   "])
def test_search_parks_treats_missing_state_and_query_as_empty(
    monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
    """A null or blank argument searches all states with no keyword filter."""
    result, calls = _search_parks(monkeypatch, state_code=value, query=value)
    assert "error" not in result
    assert len(calls) == 1
    assert "stateCode" not in calls[0]["params"]
    assert "q" not in calls[0]["params"]
