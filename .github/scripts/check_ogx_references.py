#!/usr/bin/env python3
"""Guard against re-introduced public OGX endpoint references (RHAI-57246).

RHOAI 3.6 removed OGX's public endpoints; the MaaS gateway is the supported
public entrypoint. This check fails CI when a change reintroduces a public
OGX endpoint reference — an OGX docs URL, the OGX_* CI variables, the local
OGX server flow, or the showroom quickstart.

OGX may still be mentioned deliberately (historical notes, the internal
backend, agentic_rag's local llama-stack flow pending its MaaS migration);
those live in ALLOWED_PATHS.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

# Endpoint-shaped OGX references. The bare word "ogx" in prose is fine — only
# things that would point a user or CI at an OGX endpoint are violations.
PATTERNS: dict[str, re.Pattern[str]] = {
    "ogx-docs-url": re.compile(r"ogx-ai\.github\.io"),
    "ogx-local-server": re.compile(r"localhost:8321"),
    "ogx-ci-vars": re.compile(r"\bOGX_(?:BASE_URL|MODEL_ID|API_KEY)\b"),
    "ogx-server-target": re.compile(r"\bogx-server\b"),
    "ogx-showroom": re.compile(r"ogx-showroom"),
    "ogx-run-config": re.compile(r"run_ogx_server\.yaml"),
}

# Deliberate OGX references, by path prefix (file or directory).
ALLOWED_PATHS: tuple[str, ...] = (
    # agentic_rag keeps its local llama-stack flow until its MaaS migration
    # (a RHAI-57246 follow-up, blocked on the gateway serving vector_io,
    # RHAIENG-7095): the local server provides the vector_io API it needs.
    "agents/langgraph/templates/agentic_rag/",
    # Root config for that local flow.
    "run_ogx_server.yaml",
    # Historical/reference docs that deliberately describe the OGX era.
    "docs/agentic-rag-openshell-sandbox.md",
    # This script and its tests.
    ".github/scripts/check_ogx_references.py",
    ".github/scripts/tests/test_check_ogx_references.py",
)


def is_allowed(path: str) -> bool:
    return any(path.startswith(prefix) for prefix in ALLOWED_PATHS)


def find_violations(content: str) -> list[str]:
    found = []
    for name, pattern in PATTERNS.items():
        if pattern.search(content):
            found.append(name)
    return found


def tracked_files(repo_root: Path) -> list[str]:
    result = subprocess.run(
        ["git", "ls-files"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=True,
    )
    return [line for line in result.stdout.splitlines() if line.strip()]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        default=".",
        help="Repository root (default: current directory)",
    )
    args = parser.parse_args()
    root = Path(args.root).resolve()

    failures: list[tuple[str, list[str]]] = []
    for path in tracked_files(root):
        if is_allowed(path):
            continue
        full = root / path
        try:
            content = full.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue  # binary or unreadable — not an endpoint reference
        violations = find_violations(content)
        if violations:
            failures.append((path, violations))

    if failures:
        print("Public OGX endpoint references found (RHAI-57246):")
        for path, violations in failures:
            print(f"  {path}: {', '.join(violations)}")
        print(
            "\nThe MaaS gateway replaced OGX's public endpoints in RHOAI 3.6. "
            "See docs/llm-d-deployment.md and docs/maas-quickstart.md. "
            "Deliberate references belong in the ALLOWED_PATHS of "
            ".github/scripts/check_ogx_references.py — with a ticket."
        )
        return 1
    print("No public OGX endpoint references found.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
