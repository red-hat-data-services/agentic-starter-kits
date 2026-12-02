"""Tests for the OGX reference guard (RHAI-57246)."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from check_ogx_references import find_violations, is_allowed  # noqa: E402


def test_clean_content_has_no_violations() -> None:
    content = """
    # A normal README mentioning the MaaS gateway.
    BASE_URL=https://maas-default-gateway-openshift-ingress.apps.example.com/v1
    Historical note: OGX's public endpoints were removed in RHOAI 3.6.
    """
    assert find_violations(content) == []


def test_ogx_docs_url_is_a_violation() -> None:
    assert "ogx-docs-url" in find_violations("See https://ogx-ai.github.io/docs/")


def test_ogx_ci_vars_are_violations() -> None:
    assert "ogx-ci-vars" in find_violations("OGX_BASE_URL: ${{ vars.OGX_BASE_URL }}")


def test_ogx_server_flow_is_a_violation() -> None:
    assert "ogx-server-target" in find_violations("make ogx-server")
    assert "ogx-local-server" in find_violations("BASE_URL=http://localhost:8321/v1")
    assert "ogx-run-config" in find_violations("ogx run run_ogx_server.yaml")


def test_showroom_is_a_violation() -> None:
    assert "ogx-showroom" in find_violations("docs/ogx-showroom-quickstart.md")


def test_allowlist_paths() -> None:
    assert is_allowed("agents/langgraph/templates/agentic_rag/Makefile")
    assert is_allowed("run_ogx_server.yaml")
    assert is_allowed("docs/agentic-rag-openshell-sandbox.md")
    assert not is_allowed("agents/langgraph/templates/react_agent/README.md")
    assert not is_allowed("docs/llm-d-deployment.md")
    assert not is_allowed(".github/workflows/quality-gates-pipeline.yml")
