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
from langflow_tool_runtime import FAKE_KEY, FakeRequests, run_tool

pytestmark = [pytest.mark.langflow_tool_calling, pytest.mark.unit]

FLOW_PATH = (
    Path(__file__).resolve().parents[2] / "flows" / "outdoor-activity-agent.json"
)
ALERT = {"title": "Road closed", "category": "Park Closure", "description": "x"}
ZION = {"parkCode": "zion", "fullName": "Zion National Park"}
NPS_TOOLS = {"search_parks": {"state_code": "UT"}, "get_alerts": {"park_code": "zion"}}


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


def _assert_model_chosen_with_no_default(tool: str, arg: str) -> None:
    """Assert arg is a tool argument with an empty default in all three places.

    The default lives in the template, the component code and the tool
    metadata; all three must agree or the model sees a hidden fixed value.
    """
    entry = _tools()[tool]
    field = entry["template"][arg]
    code_input = _input_kwargs(entry["template"]["code"]["value"], arg)
    meta_arg = entry["meta"]["args"].get(arg)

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


@pytest.mark.parametrize("arg", ["state_code", "query"])
def test_search_parks_args_are_model_chosen_with_no_hidden_filter(arg: str) -> None:
    """search_parks arguments must be tool arguments with empty defaults.

    A fixed state_code of "CO" sent every search to Colorado, so
    "Find national parks in Utah" came back with Colorado parks. A query
    default of "hiking" silently filtered state-only searches to hiking.
    """
    _assert_model_chosen_with_no_default("search_parks", arg)


@pytest.mark.parametrize("arg", ["latitude", "longitude"])
def test_forecast_coordinates_are_tool_args_with_no_default(arg: str) -> None:
    """get_forecast must take the location's coordinates from the model.

    Fixed coordinates answered every weather question with the weather at
    Rocky Mountain National Park, whatever city the user named.
    """
    _assert_model_chosen_with_no_default("get_forecast", arg)


def test_forecast_timezone_follows_the_location() -> None:
    """A fixed timezone shifts daily values for places outside it; use auto."""
    template = _tools()["get_forecast"]["template"]
    assert template["timezone"]["value"] == "auto"
    assert _input_kwargs(template["code"]["value"], "timezone")["value"] == "auto"


def test_get_alerts_has_no_default_park_code() -> None:
    """A default of "romo" returned Rocky Mountain's alerts for any park."""
    _assert_model_chosen_with_no_default("get_alerts", "park_code")


@pytest.mark.parametrize(
    "component",
    [
        "OpenMeteoForecastComponent",
        "NPSSearchParksComponent",
        "NPSParkAlertsComponent",
    ],
)
def test_tool_code_hash_matches_code(component: str) -> None:
    """Langflow stores sha256(code)[:12]; a stale hash marks the node as edited."""
    for node in _nodes():
        if node["data"].get("type") != component:
            continue
        node_data = node["data"]["node"]
        code = node_data["template"]["code"]["value"]
        expected = hashlib.sha256(code.encode()).hexdigest()[:12]
        assert node_data["metadata"]["code_hash"] == expected
        return
    raise AssertionError(f"{component} node not found")


def test_prompt_resolves_unknown_park_code_before_alerts() -> None:
    """get_alerts with a guessed code returns another park's alerts or none.

    The alerts-only rule must send the model to NPS Search Parks for the
    code unless it is certain of it, including when a code the user gave
    belongs to a different park than the one they named, and that search
    must be by the park's name. This guards the instruction text only;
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
    # A search with no query and no state returns 5 parks nationwide.
    assert "set query to the park's name" in prompts[0]


def test_prompt_passes_every_search_parks_argument() -> None:
    """Langflow reuses the component and sets only the arguments passed.

    An omitted state_code keeps the value from the previous search_parks
    call in the run, so the prompt must ask for both arguments every time.
    """
    prompts = [
        node["data"]["node"]["template"]["system_prompt"]["value"]
        for node in _nodes()
        if "system_prompt" in node["data"].get("node", {}).get("template", {})
    ]
    assert len(prompts) == 1, f"expected one agent prompt, found {len(prompts)}"
    assert "Always pass both state_code and query" in prompts[0]


def test_prompt_tells_model_to_pass_coordinates() -> None:
    """The forecast tool needs coordinates; the prompt must say to pass them."""
    prompts = [
        node["data"]["node"]["template"]["system_prompt"]["value"]
        for node in _nodes()
        if "system_prompt" in node["data"].get("node", {}).get("template", {})
    ]
    assert len(prompts) == 1, f"expected one agent prompt, found {len(prompts)}"
    assert "pass them as the latitude and longitude arguments" in prompts[0]
    # The tool schema types them as strings; a bare JSON number fails validation.
    assert "as strings" in prompts[0]


def _run_tool(
    monkeypatch: pytest.MonkeyPatch, tool: str, fake: FakeRequests, **values: Any
) -> dict[str, Any]:
    """Run the named tool's component code offline and return its data."""
    code = _tools()[tool]["template"]["code"]["value"]
    return run_tool(monkeypatch, code, tool, fake, **values)


def _search_parks(monkeypatch: pytest.MonkeyPatch, **values: Any) -> tuple:
    """Run search_parks offline; return its data and the recorded requests."""
    fake = FakeRequests()
    return _run_tool(monkeypatch, "search_parks", fake, **values), fake.calls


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


@pytest.mark.parametrize("tool", sorted(NPS_TOOLS))
def test_nps_key_goes_in_header_not_url(
    monkeypatch: pytest.MonkeyPatch, tool: str
) -> None:
    """The NPS key belongs in the X-Api-Key header, never in the URL or query."""
    fake = FakeRequests()
    _run_tool(monkeypatch, tool, fake, api_key=FAKE_KEY, **NPS_TOOLS[tool])
    assert fake.calls
    for call in fake.calls:
        assert call.get("headers", {}).get("X-Api-Key") == FAKE_KEY
        assert FAKE_KEY not in call["url"]
        assert FAKE_KEY not in json.dumps(call.get("params", {}))


@pytest.mark.parametrize("status", [429, 503])
@pytest.mark.parametrize("tool", sorted(NPS_TOOLS))
def test_nps_http_error_returns_status_only(
    monkeypatch: pytest.MonkeyPatch, tool: str, status: int
) -> None:
    """HTTP error text carries the request URL; the tool must return only the status."""
    fake = FakeRequests(status=status)
    result = _run_tool(monkeypatch, tool, fake, api_key=FAKE_KEY, **NPS_TOOLS[tool])
    assert FAKE_KEY not in json.dumps(result)
    assert "url" not in result["error"].lower()
    assert str(status) in result["error"]


@pytest.mark.parametrize(
    ("tool", "values"),
    [
        ("search_parks", {"state_code": "UT", "api_key": FAKE_KEY}),
        ("get_alerts", {"park_code": "zion", "api_key": FAKE_KEY}),
        ("get_forecast", {"latitude": "42.36", "longitude": "-71.06"}),
    ],
)
def test_unexpected_error_text_is_not_returned(
    monkeypatch: pytest.MonkeyPatch, tool: str, values: dict[str, Any]
) -> None:
    """Raw exception text can carry URLs or keys; tools return a fixed message."""
    leak = f"boom https://example.invalid/?api_key={FAKE_KEY}"
    fake = FakeRequests(raise_exc=ValueError(leak))
    result = _run_tool(monkeypatch, tool, fake, **values)
    assert "error" in result
    assert "boom" not in result["error"]
    assert FAKE_KEY not in json.dumps(result)


def test_forecast_http_error_returns_status_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Open-Meteo errors return only the status, like the NPS tools."""
    fake = FakeRequests(status=500)
    result = _run_tool(
        monkeypatch, "get_forecast", fake, latitude="42.36", longitude="-71.06"
    )
    assert result["error"] == "HTTP error: status 500"


def test_forecast_sends_model_coordinates_and_auto_timezone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The model's coordinates reach the API, with the location's own timezone."""
    fake = FakeRequests()
    _run_tool(monkeypatch, "get_forecast", fake, latitude="42.36", longitude="-71.06")
    params = fake.calls[0]["params"]
    assert (params["latitude"], params["longitude"]) == ("42.36", "-71.06")
    assert params["timezone"] == "auto"


@pytest.mark.parametrize(
    "coords",
    [
        {"latitude": "", "longitude": "-71.06"},
        {"latitude": "42.36", "longitude": "  "},
        {"latitude": None, "longitude": "-71.06"},
    ],
)
def test_forecast_without_coordinates_returns_error_without_calling_api(
    monkeypatch: pytest.MonkeyPatch, coords: dict[str, str | None]
) -> None:
    """Missing coordinates must not fall back to a fixed location."""
    fake = FakeRequests()
    result = _run_tool(monkeypatch, "get_forecast", fake, **coords)
    assert fake.calls == []
    assert "latitude and longitude" in result["error"]


@pytest.mark.parametrize("park_code", ["", "   "])
def test_get_alerts_without_code_returns_error_without_calling_api(
    monkeypatch: pytest.MonkeyPatch, park_code: str
) -> None:
    """Missing park_code must not fall back to a fixed park."""
    fake = FakeRequests()
    result = _run_tool(
        monkeypatch, "get_alerts", fake, park_code=park_code, api_key=FAKE_KEY
    )
    assert fake.calls == []
    assert "park_code" in result["error"]
    assert "alerts" not in result


@pytest.mark.parametrize(
    ("latitude", "longitude", "sent"),
    [
        (0, 0, ("0", "0")),
        (42.36, -71.06, ("42.36", "-71.06")),
        (" 42.36 ", "-71.06", ("42.36", "-71.06")),
    ],
)
def test_forecast_accepts_zero_and_numeric_coordinates(
    monkeypatch: pytest.MonkeyPatch,
    latitude: Any,
    longitude: Any,
    sent: tuple[str, str],
) -> None:
    """0 is a real coordinate (equator, prime meridian), and numbers are valid."""
    fake = FakeRequests()
    result = _run_tool(
        monkeypatch, "get_forecast", fake, latitude=latitude, longitude=longitude
    )
    assert "error" not in result
    assert (
        fake.calls[0]["params"]["latitude"],
        fake.calls[0]["params"]["longitude"],
    ) == sent


@pytest.mark.parametrize(
    "coords",
    [
        {"latitude": "Boston", "longitude": "-71.06"},
        {"latitude": "42.36", "longitude": "71W"},
        {"latitude": "nan", "longitude": "-71.06"},
        {"latitude": "42.36", "longitude": "inf"},
        {"latitude": "1e2", "longitude": "-71.06"},
        {"latitude": "4_2", "longitude": "-71.06"},
        {"latitude": "90.01", "longitude": "-71.06"},
        {"latitude": "-91", "longitude": "-71.06"},
        {"latitude": "42.36", "longitude": "180.5"},
        {"latitude": float("nan"), "longitude": -71.06},
    ],
)
def test_forecast_rejects_non_numeric_coordinates_without_calling_api(
    monkeypatch: pytest.MonkeyPatch, coords: dict[str, str]
) -> None:
    """A place name, a non-finite or out-of-range value gets a usable error.

    Open-Meteo answers these with an opaque 400.
    """
    fake = FakeRequests()
    result = _run_tool(monkeypatch, "get_forecast", fake, **coords)
    assert fake.calls == []
    assert "decimal" in result["error"]


@pytest.mark.parametrize("tool", sorted(NPS_TOOLS))
def test_nps_requests_do_not_follow_redirects(
    monkeypatch: pytest.MonkeyPatch, tool: str
) -> None:
    """requests forwards X-Api-Key on a cross-host redirect, so never follow one."""
    fake = FakeRequests()
    _run_tool(monkeypatch, tool, fake, api_key=FAKE_KEY, **NPS_TOOLS[tool])
    assert fake.calls
    assert all(call.get("allow_redirects") is False for call in fake.calls)


@pytest.mark.parametrize("tool", sorted(NPS_TOOLS))
def test_nps_redirect_returns_status_error(
    monkeypatch: pytest.MonkeyPatch, tool: str
) -> None:
    """A redirect response is an error the model sees, not an empty result."""
    fake = FakeRequests(status=302)
    result = _run_tool(monkeypatch, tool, fake, api_key=FAKE_KEY, **NPS_TOOLS[tool])
    assert len(fake.calls) == 1
    assert "302" in result["error"]
    assert FAKE_KEY not in json.dumps(result)


def test_get_alerts_reports_the_normalised_park_code(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The result names the code that was queried, trimmed and upper-cased."""
    fake = FakeRequests(payloads={"/alerts": {"data": [ALERT]}})
    result = _run_tool(
        monkeypatch, "get_alerts", fake, park_code=" Zion ", api_key=FAKE_KEY
    )
    assert fake.calls[0]["params"]["parkCode"] == "zion"
    assert result["park_code"] == "ZION"


def test_get_alerts_with_alerts_does_not_look_up_the_park(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Alerts came back, so the code matched a park; one request is enough."""
    fake = FakeRequests(payloads={"/alerts": {"data": [ALERT]}})
    result = _run_tool(
        monkeypatch, "get_alerts", fake, park_code="zion", api_key=FAKE_KEY
    )
    assert len(fake.calls) == 1
    assert result["total_alerts"] == 1


def test_get_alerts_unknown_code_is_an_error_not_no_alerts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """NPS returns no alerts for a mistyped code; that is not "no alerts"."""
    fake = FakeRequests(payloads={"/parks": {"data": [], "total": 0}})
    result = _run_tool(
        monkeypatch, "get_alerts", fake, park_code="zoin", api_key=FAKE_KEY
    )
    assert [c["url"].rsplit("/", 1)[-1] for c in fake.calls] == ["alerts", "parks"]
    assert fake.calls[1]["params"]["parkCode"] == "zoin"
    assert "alerts" not in result
    assert "ZOIN" in result["error"]
    assert "search_parks" in result["error"]


def test_get_alerts_no_alerts_for_a_verified_park_names_the_park(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No alerts for a real park says which park, so the model can check it."""
    fake = FakeRequests(payloads={"/parks": {"data": [ZION], "total": 1}})
    result = _run_tool(
        monkeypatch, "get_alerts", fake, park_code="zion", api_key=FAKE_KEY
    )
    assert "error" not in result
    assert result["park_name"] == "Zion National Park"
    assert result["total_alerts"] == 0
    assert result["alerts"] == ["No active alerts for Zion National Park"]


def test_get_alerts_ignores_parks_with_a_different_code(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Only an exact park code match verifies the code."""
    fake = FakeRequests(payloads={"/parks": {"data": [ZION], "total": 1}})
    result = _run_tool(
        monkeypatch, "get_alerts", fake, park_code="zinn", api_key=FAKE_KEY
    )
    assert len(fake.calls) == 2  # alerts, then the park lookup
    assert "alerts" not in result
    assert "Unknown park code ZINN" in result["error"]


@pytest.mark.parametrize(
    "alerts_payload",
    [{"errors": [{"message": "bad request"}]}, {"data": None}, {"data": "none"}],
)
def test_get_alerts_without_an_alert_list_is_an_error_not_no_alerts(
    monkeypatch: pytest.MonkeyPatch, alerts_payload: dict[str, Any]
) -> None:
    """A response with no alert list cannot show that a park has no alerts."""
    fake = FakeRequests(
        payloads={"/alerts": alerts_payload, "/parks": {"data": [ZION], "total": 1}}
    )
    result = _run_tool(
        monkeypatch, "get_alerts", fake, park_code="zion", api_key=FAKE_KEY
    )
    assert len(fake.calls) == 1
    assert "alerts" not in result
    assert "ZION" in result["error"]
    assert "no alert list" in result["error"]


@pytest.mark.parametrize(
    ("latitude", "longitude"),
    [("90", "180"), ("-90", "-180"), ("-0.5", ".5")],
)
def test_forecast_accepts_coordinates_at_the_range_limits(
    monkeypatch: pytest.MonkeyPatch, latitude: str, longitude: str
) -> None:
    """The poles and the antimeridian are valid coordinates."""
    fake = FakeRequests()
    result = _run_tool(
        monkeypatch, "get_forecast", fake, latitude=latitude, longitude=longitude
    )
    assert "error" not in result
    assert len(fake.calls) == 1


@pytest.mark.parametrize(
    "park_code", ["arch,brca", "yel", "yellow", "ye1l", "yell zion"]
)
def test_get_alerts_rejects_anything_but_one_park_code(
    monkeypatch: pytest.MonkeyPatch, park_code: str
) -> None:
    """NPS park codes are four letters; a list or a typo must not reach NPS.

    NPS accepts comma-separated codes, so "arch,brca" would otherwise query
    two parks and fail the single-park existence check.
    """
    fake = FakeRequests(payloads={"/parks": {"data": [ZION], "total": 1}})
    result = _run_tool(
        monkeypatch, "get_alerts", fake, park_code=park_code, api_key=FAKE_KEY
    )
    assert fake.calls == []
    assert "alerts" not in result
    assert "four-letter" in result["error"]
    assert "search_parks" in result["error"]


def test_get_alerts_accepts_a_code_in_any_case(monkeypatch: pytest.MonkeyPatch) -> None:
    """A valid code with capitals or spaces is normalised, not rejected."""
    fake = FakeRequests(payloads={"/alerts": {"data": [ALERT]}})
    result = _run_tool(
        monkeypatch, "get_alerts", fake, park_code=" YELL ", api_key=FAKE_KEY
    )
    assert fake.calls[0]["params"]["parkCode"] == "yell"
    assert result["total_alerts"] == 1


def test_prompt_checks_alerts_before_recommending_any_park_for_an_activity() -> None:
    """Good weather is not enough: a closed park makes a hike a bad idea.

    Whether the user named the park ("Is it safe to hike in Yellowstone
    tomorrow?") or the agent found it with NPS Search Parks ("hiking near
    Denver"), the agent must check alerts for each park it recommends.
    """
    prompts = [
        node["data"]["node"]["template"]["system_prompt"]["value"]
        for node in _nodes()
        if "system_prompt" in node["data"].get("node", {}).get("template", {})
    ]
    assert len(prompts) == 1, f"expected one agent prompt, found {len(prompts)}"
    assert (
        "whether the user named it or you found it with NPS Search Parks" in prompts[0]
    )
    assert "call NPS Park Alerts for each park you recommend" in prompts[0]


def test_golden_park_activity_query_expects_alerts() -> None:
    """The Denver hiking query recommends parks, so it must expect get_alerts."""
    denver = [q for q in load_golden() if "hiking near Denver" in q["query"]]
    assert len(denver) == 1
    assert set(denver[0]["expected_tools"]) == {
        "search_parks",
        "get_forecast",
        "get_alerts",
    }


def test_prompt_forecasts_each_recommended_park_at_its_coordinates() -> None:
    """A park can be far from the city the user named, and higher up.

    Weather for Denver says little about Rocky Mountain National Park, so
    the agent must call the forecast once per recommended park, at most 3
    like the alerts check, with that park's coordinates from NPS Search
    Parks. This guards the instruction text only.
    """
    prompts = [
        node["data"]["node"]["template"]["system_prompt"]["value"]
        for node in _nodes()
        if "system_prompt" in node["data"].get("node", {}).get("template", {})
    ]
    assert len(prompts) == 1, f"expected one agent prompt, found {len(prompts)}"
    assert "for each park you recommend, at most 3" in prompts[0]
    assert "call Open-Meteo Forecast once for each park you recommend" in prompts[0]
    assert "the latitude and longitude NPS Search Parks returned for it" in prompts[0]
    assert "Do not use the coordinates of a city the user named" in prompts[0]
    assert "as well as Open-Meteo Forecast" not in prompts[0]


def test_golden_park_activity_query_expects_a_forecast_per_park() -> None:
    """The Denver hiking query must expect as many forecasts as alert checks."""
    denver = [q for q in load_golden() if "hiking near Denver" in q["query"]]
    assert len(denver) == 1
    per_park = denver[0].get("per_park_tools", [])
    assert set(per_park) == {"get_alerts", "get_forecast"}
    assert set(per_park) <= set(denver[0]["expected_tools"])


def test_search_parks_returns_park_coordinates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The per-park forecast needs each park's coordinates from search_parks."""
    park = {**ZION, "latitude": "37.29839254", "longitude": "-113.0265138"}
    fake = FakeRequests(payloads={"/parks": {"data": [park], "total": 1}})
    result = _run_tool(
        monkeypatch, "search_parks", fake, state_code="UT", api_key=FAKE_KEY
    )
    assert result["parks"][0]["latitude"] == "37.29839254"
    assert result["parks"][0]["longitude"] == "-113.0265138"


@pytest.mark.parametrize(
    "parks_payload",
    [{"errors": [{"message": "bad request"}]}, {"data": None}, {"data": "none"}],
)
def test_get_alerts_without_a_park_list_cannot_call_the_code_unknown(
    monkeypatch: pytest.MonkeyPatch, parks_payload: dict[str, Any]
) -> None:
    """A park lookup with no park list proves nothing about the code."""
    fake = FakeRequests(payloads={"/alerts": {"data": []}, "/parks": parks_payload})
    result = _run_tool(
        monkeypatch, "get_alerts", fake, park_code="zion", api_key=FAKE_KEY
    )
    assert len(fake.calls) == 2
    assert "alerts" not in result
    assert "Unknown park code" not in result["error"]
    assert "cannot confirm" in result["error"]
    assert "ZION" in result["error"]
