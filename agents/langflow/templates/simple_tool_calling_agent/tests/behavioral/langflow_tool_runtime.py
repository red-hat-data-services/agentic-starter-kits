"""Run component code from the flow JSON against stub lfx and requests modules.

This checks the tool bodies without Langflow or the network.
"""

from __future__ import annotations

import sys
import types
from typing import Any

import pytest


class _Response:
    def __init__(self, url: str, payload: dict[str, Any]) -> None:
        self.status_code = 200
        self.url = url
        self._payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, Any]:
        return self._payload


class FakeRequests(types.ModuleType):
    """Stand-in for the requests module that records every GET."""

    def __init__(self) -> None:
        super().__init__("requests")
        self.exceptions = types.SimpleNamespace(
            HTTPError=type("HTTPError", (Exception,), {}),
            Timeout=type("Timeout", (Exception,), {}),
        )
        self.calls: list[dict[str, Any]] = []

    def get(self, url: str, **kwargs: Any) -> _Response:
        self.calls.append({"url": url, **kwargs})
        return _Response(url, {"data": [], "total": 0})


def _make_input(**kwargs: Any) -> dict[str, Any]:
    return kwargs


def _stub_lfx(monkeypatch: pytest.MonkeyPatch, fake: FakeRequests) -> None:
    modules = {
        "lfx": types.ModuleType("lfx"),
        "lfx.custom": types.ModuleType("lfx.custom"),
        "lfx.inputs": types.ModuleType("lfx.inputs"),
        "lfx.template": types.ModuleType("lfx.template"),
        "lfx.schema": types.ModuleType("lfx.schema"),
    }
    modules["lfx.custom"].Component = type("Component", (), {})
    for name in ("StrInput", "IntInput", "MultilineInput", "SecretStrInput"):
        setattr(modules["lfx.inputs"], name, _make_input)
    modules["lfx.template"].Output = _make_input
    modules["lfx.schema"].Data = lambda data: types.SimpleNamespace(data=data)
    for name, module in {**modules, "requests": fake}.items():
        monkeypatch.setitem(sys.modules, name, module)


def run_tool(
    monkeypatch: pytest.MonkeyPatch,
    code: str,
    method: str,
    fake: FakeRequests,
    **values: Any,
) -> dict[str, Any]:
    """Exec component code, set its inputs and return the tool method's data."""
    _stub_lfx(monkeypatch, fake)
    # The NPS components use SecretStrInput without importing it.
    namespace: dict[str, Any] = {"SecretStrInput": _make_input}
    exec(compile(code, f"<{method}>", "exec"), namespace)  # noqa: S102
    base = sys.modules["lfx.custom"].Component
    component_cls = next(
        v
        for v in namespace.values()
        if isinstance(v, type) and v is not base and issubclass(v, base)
    )
    component = component_cls()
    for spec in component_cls.inputs:
        setattr(component, spec["name"], spec.get("value", ""))
    for name, value in values.items():
        setattr(component, name, value)
    return getattr(component, method)().data
