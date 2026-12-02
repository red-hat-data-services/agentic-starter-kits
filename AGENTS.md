# Agentic Starter Kits

Collection of production-ready LLM agent templates for Red Hat OpenShift (LangGraph, LlamaIndex, CrewAI, AutoGen, Langflow, Google ADK, and more). See `agents/` for the full list. Most agents share a common FastAPI API contract and Helm-based deployment; see [Non-standard agents](#non-standard-agents) for exceptions.

## Structure

- `agents/<framework>/templates/<agent_name>/` - self-contained agent templates (Makefile, Dockerfile, pyproject.toml, src/, tests/)
- `agents/<framework>/examples/<agent_name>/` - business use-case demos built on templates
- `agents/<framework>/deployment/` - per-framework Helm charts for deployment
- `components/<component_name>/` - shared reusable components (Python packages for cross-agent concerns like auth/tracing, or Helm charts for shared infrastructure like databases)
- `docs/` - guides for local dev, deployment, and adding new agents

## Commands

```bash
# Run from any standard agent directory (e.g., agents/langgraph/templates/react_agent/)
make init       # create .env from .env.example
make env        # create venv + install deps with uv
make run-app    # start FastAPI dev server (port 8000)
make test       # run pytest
make build      # build container image (podman/docker)
make push       # pushes to the registry specified in CONTAINER_IMAGE
make deploy     # deploy to OpenShift/K8s via Helm
make dry-run    # preview Helm manifests
```

## Single-file verification

```bash
# Lint a single file
ruff check path/to/file.py

# Format-check a single file
ruff format --check path/to/file.py
```

## Code style

- Python >=3.12, <3.14. Use `uv` as package manager -- never `pip` directly
- FastAPI for all web endpoints
- All agents must expose `POST /chat/completions` (JSON + SSE) and `GET /health`
- Source code in `src/<agent_name>/` within each agent directory
- Keep agents self-contained -- never import from another agent's `src/`
- Shared cross-agent code belongs in `components/` and should be consumed as package dependencies (not path imports into agent `src/`)

## Workflow

- `cd` into the agent directory first -- Makefiles use relative paths and read `agent.yaml` at runtime
- Check `agent.yaml` to discover required env vars before editing `.env.example`
- Run `make test` before committing (prefer over bare pytest). Some agents have placeholder tests only -- check before assuming coverage
- Never commit `.env` files -- only `.env.example` templates
- Standard containers: UBI9 base (`registry.access.redhat.com/ubi9/python-312`), non-root UID 1001, port 8080

## Pre-commit hooks

Sections below summarize [CONTRIBUTING.md](CONTRIBUTING.md) for AI harnesses that
read this file first; see that doc for full details.

This repo uses pre-commit hooks (defined in `.pre-commit-config.yaml`). They run
automatically on `git commit` and enforce:

- Conventional Commits format on commit messages
- Branch protection (`no-commit-to-branch`) -- blocks direct commits to `main`
- Python linting and formatting via `ruff`
- Markdown linting via `markdownlint`
- GitHub Actions workflow validation via `actionlint`
- Link checking on markdown files via `lychee`
- Secret scanning via `gitleaks` (API keys, tokens, passwords -- broader than
  the private-key check)
- Lock file sync (`uv lock` on modified `pyproject.toml`)
- File-hygiene checks (trailing whitespace, end-of-file newline, YAML/JSON/TOML
  validation, merge conflict markers, large files, debug statements, private keys)

When a pre-commit hook modifies a file (e.g., ruff auto-fix, uv.lock update), the
commit will fail with "files were modified by this hook." Stage the modified files and
commit again.

## Dependency management

Every agent directory with a `pyproject.toml` must also have a committed `uv.lock`.
When modifying dependencies:

- Use lower-bound pins (`>=1.2.0`) in `pyproject.toml` -- avoid upper-bound caps
  unless a dependency has known breaking changes
- The `uv-lock` pre-commit hook auto-runs `uv lock` when `pyproject.toml` changes
- Always commit `uv.lock` alongside `pyproject.toml` changes

## Commit message format

This repo enforces Conventional Commits. PR titles become the commit message on `main`
(squash merge). Use the format:

```text
<type>(optional scope): <description>
```

Allowed types: `feat`, `fix`, `docs`, `chore`, `test`, `perf`, `refactor`, `ci`,
`build`, `style`, `revert`. Add `!` after type/scope for breaking changes.

## Linking PRs to Jira

Include a Jira ticket ID (e.g., `RHAIENG-123`) in the PR title, branch name, or
description so the PR automatically appears under Development on the Jira issue.

## Tooling preferences

- Prefer the Atlassian MCP server for Jira and Confluence access in this repository when it is available and authorized
- Fall back to direct HTTP/API calls only when the Atlassian MCP server is unavailable or does not expose the needed capability

## Boundaries

- Don't modify `agents/<framework>/deployment/` chart templates unless explicitly requested
- Don't modify CONTRIBUTING.md, CI config, or root Makefile without asking
- Don't refactor other agents when working on one agent
- Don't change the API contract (`POST /chat/completions`, `GET /health`) without discussion
- When unsure if an agent is standard, check its Makefile and Dockerfile first

## Non-standard agents

Several agents diverge significantly from the standard pattern:

**langflow/templates/simple_tool_calling_agent** - Podman Compose flow-import deployment, not standalone FastAPI. No Dockerfile, pyproject.toml, main.py, or src/. Has `tests/integration/` (pre-deployed health check only). Different Makefile targets (`init`, `ollama`, `run`, `stop`, `clean`, `test-integration`). Uses infra-only env vars (PostgreSQL, Langfuse, Ollama) -- not `API_KEY`/`BASE_URL`/`MODEL_ID`.

**a2a/templates/langgraph_crewai_agent** - Uses `python:3.12-slim` (not UBI9), PYTHONPATH `/app` (not `/opt/app-root/src`), `agents/a2a/deployment/` chart, `template.env` (not `.env.example`), `entrypoint.sh` (not `main.py`), Starlette (not FastAPI). No tests/ directory.

**openclaw/deployment** - Kustomize-based deployment of OpenClaw on OpenShift. Uses a pre-built image pinned by digest (`ghcr.io/openclaw/openclaw@sha256:...`), not a Dockerfile. Kustomize overlays for customization (model endpoint, storage class). No Makefile, no FastAPI, no src/. Port 18789 (gateway).

**codex/deployment** - CLI-based coding agent (OpenAI Codex CLI, Apache 2.0). `Containerfile` installs Codex via npm (pre-built upstream binary with disclaimer); `Containerfile.base` available as source-built alternative. No Makefile, no pyproject.toml, no FastAPI, no `/chat/completions`, no tests/. Uses `entrypoint.sh` for runtime config, `sleep infinity` for `oc exec` access. Requires vLLM with Responses API (`/v1/responses`) and non-harmony models.

**claude-code** - Claude Code on OpenShift deployment guide. No `src/`, no `pyproject.toml`, no standard Makefile targets. Uses Containerfile with Anthropic's native installer. Do not redistribute built images (proprietary binary). See `agents/claude-code/README.md` for backend configurations (Anthropic API, Vertex AI, vLLM, MaaS gateway).

**opencode** - OpenCode on OpenShift (Kustomize deployment, Containerfiles, templates, MLflow/A2A overlays). No standard agent `src/` or Makefile. See `agents/opencode/README.md`.

## MLflow tracing

All agent templates must include MLflow tracing integration (opt-in via
`MLFLOW_TRACKING_URI`). When adding or modifying tracing:

- Tracing module goes in `src/<package>/tracing.py`
- Call `enable_tracing()` as the first line in the FastAPI `lifespan()` function
- MLflow is an optional dependency under the `tracing` extra in `pyproject.toml`
- See `tracing.md` at the repo root for the full architecture and autolog levels

## Common gotchas

- `agent.yaml` is read at runtime by Makefile -- if malformed, all make targets break
- Port mapping: local dev = `8000`, container = `8080` -- don't mix these up. (OGX's former local port `8321` is retired; local dev talks to Ollama on `11434` or the MaaS gateway on `443`.)
- `images/` dir is copied into build context temporarily by `make build` -- don't put large files there
- Makefile auto-detects podman over docker -- set `CONTAINER_CLI` to override
- Helm secrets via `.helm-secrets.yaml` (generated by Makefile, never committed)

## References

- [docs/local-development.md](docs/local-development.md) -- local setup
- [docs/openshift-deployment.md](docs/openshift-deployment.md) -- OpenShift deployment
- [docs/adding-a-new-agent.md](docs/adding-a-new-agent.md) -- new agent template
- [CONTRIBUTING.md](CONTRIBUTING.md) -- commit conventions, PR process
