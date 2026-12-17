"""Run component code from the flow JSON against stub lfx and requests modules.

This checks the tool bodies without Langflow or the network.
"""

from __future__ import annotations

import sys
import types
from typing import Any

import pytest

FAKE_KEY = "fake-nps-key-0123456789"


class _HTTPError(Exception):
    def __init__(self, message: str, response: Any = None) -> None:
        super().__init__(message)
        self.response = response


class _Timeout(Exception):
    pass


class _Response:
    def __init__(self, status: int, url: str, payload: dict[str, Any]) -> None:
        self.status_code = status
        self.url = url
        self._payload = payload

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            # requests puts the full URL, query string included, in this message.
            raise _HTTPError(
                f"{self.status_code} Error for url: {self.url}?api_key={FAKE_KEY}",
                response=self,
            )

    def json(self) -> dict[str, Any]:
        return self._payload


class FakeRequests(types.ModuleType):
    """Stand-in for the requests module that records every GET."""

    def __init__(
        self,
        status: int = 200,
        raise_exc: Exception | None = None,
        payloads: dict[str, dict[str, Any]] | None = None,
    ) -> None:
        """payloads maps a URL suffix such as "/alerts" to the JSON it returns."""
        super().__init__("requests")
        self.exceptions = types.SimpleNamespace(HTTPError=_HTTPError, Timeout=_Timeout)
        self.calls: list[dict[str, Any]] = []
        self._status = status
        self._raise = raise_exc
        self._payloads = payloads or {}

    def get(self, url: str, **kwargs: Any) -> _Response:
        self.calls.append({"url": url, **kwargs})
        if self._raise is not None:
            raise self._raise
        payload = next(
            (p for suffix, p in self._payloads.items() if url.endswith(suffix)),
            {"data": [], "total": 0},
        )
        return _Response(self._status, url, payload)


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
    namespace: dict[str, Any] = {}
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
