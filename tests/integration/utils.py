from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

import httpx
import yaml

logger = logging.getLogger(__name__)


def resolve_agent_dir(test_file: str | Path) -> Path:
    test_path = Path(test_file).resolve()
    agent_dir = test_path.parents[2]
    agent_config = agent_dir / "agent.yaml"
    if not agent_config.is_file():
        raise FileNotFoundError(
            f"Could not find agent.yaml from test file {test_path}; "
            f"expected {agent_config}"
        )
    return agent_dir


def load_agent_name(agent_dir: str | Path) -> str:
    data = yaml.safe_load((Path(agent_dir) / "agent.yaml").read_text())
    if not isinstance(data, dict) or "name" not in data:
        raise ValueError(f"No 'name' field in {agent_dir}/agent.yaml")
    return str(data["name"]).strip()


_REDACT_PATTERNS = [
    re.compile(r"(API_KEY=)\S+"),
    re.compile(r"(NVIDIA_API_KEY=)\S+"),
    re.compile(r'(apiKey:\s*")[^"]*"'),
    re.compile(r'(--set\s+secrets\.apiKey=")[^"]*"'),
    re.compile(r"(--set\s+secrets\.apiKey=)\S+"),
    re.compile(r"(--from-literal=api-key=)\S+"),
    re.compile(r"(--from-literal=nvidia-api-key=)\S+"),
    re.compile(r"(VECTOR_STORE_ID=)\S+"),
    re.compile(r'(--set\s+env\.VECTOR_STORE_ID=")[^"]*"'),
    re.compile(r"(--set\s+env\.VECTOR_STORE_ID=)\S+"),
    re.compile(r"(POSTGRES_PASSWORD=)\S+"),
    re.compile(r'(postgresPassword:\s*")[^"]*"'),
    re.compile(r'(--set\s+secrets\.postgresPassword=")[^"]*"'),
    re.compile(r"(--set\s+secrets\.postgresPassword=)\S+"),
    re.compile(r"(POSTGRES_USER=)\S+"),
    re.compile(r"(MLFLOW_TRACKING_TOKEN=)\S+"),
    # Password in a connection URL: scheme://user:PASSWORD@host, user optional.
    # The password stops at "/" (RFC 3986 userinfo has none), so host:port/path@digest
    # stays intact and each "://" is scanned only up to the next "/".
    re.compile(r"(://[^:/@\s]*:)[^@/\s]+(?=@)"),
    # Free-text secret shapes (event messages, oc errors, make output). Errs toward
    # over-redaction: an Authorization header loses its whole value.
    re.compile(r"""(?i)(\bauthorization["']?\s*[:=]\s*["']?)[^"'\n]+"""),
    re.compile(r"(?i)(\bbearer\s+)[A-Za-z0-9._~+/=-]+"),
    # Matches from the secret word on; any name prefix before it is left as is.
    # A "[\w.-]*" prefix here made long unbroken tokens take quadratic time.
    re.compile(
        r"(?i)((?:api[_-]?key|apikey|token|secret|password|passwd"
        r"|access[_-]?key)[\"']?\s*[:=]\s*)(?:\"[^\"]*\"|'[^']*'|[^\s,;}'\"]+)"
    ),
]


def _redact(text: str | bytes) -> str:
    if isinstance(text, bytes):
        text = text.decode("utf-8", errors="replace")
    for pattern in _REDACT_PATTERNS:
        text = pattern.sub(r"\1***REDACTED***", text)
    return text


class MakeTargetError(Exception):
    def __init__(self, target: str, returncode: int, stdout: str, stderr: str):
        self.target = target
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr
        super().__init__(
            f"make {target} failed (exit {returncode})\n"
            f"--- stdout ---\n{_redact(stdout)}\n"
            f"--- stderr ---\n{_redact(stderr)}"
        )


class RouteNotFoundError(Exception):
    def __init__(self, agent_name: str, stderr: str = ""):
        self.agent_name = agent_name
        self.stderr = stderr
        detail = f"\noc stderr: {stderr}" if stderr else ""
        super().__init__(f"No route found for {agent_name}{detail}")


class HealthCheckError(Exception):
    def __init__(self, url: str, attempts: int):
        self.url = url
        self.attempts = attempts
        super().__init__(f"Health check failed after {attempts} attempts: {url}")


def run_make(
    target: str,
    cwd: str | Path,
    timeout: int = 300,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    merged_env = os.environ.copy()
    if env:
        merged_env.update(env)

    try:
        result = subprocess.run(
            ["make", target],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=merged_env,
        )
    except subprocess.TimeoutExpired as exc:
        raise MakeTargetError(
            target,
            returncode=-1,
            stdout=exc.stdout or "",
            stderr=f"Timed out after {timeout}s",
        ) from exc

    if result.returncode != 0:
        raise MakeTargetError(target, result.returncode, result.stdout, result.stderr)

    return result


def _run_oc_command(
    args: list[str],
    *,
    timeout: int = 30,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        ["oc", *args],
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    if check and result.returncode != 0:
        raise RuntimeError(
            f"oc {' '.join(args)} failed ({result.returncode})\n"
            f"stdout: {_redact(result.stdout)}\n"
            f"stderr: {_redact(result.stderr)}"
        )
    return result


def create_serviceaccount(name: str, namespace: str) -> None:
    result = _run_oc_command(
        ["create", "serviceaccount", name, "-n", namespace],
        timeout=30,
        check=False,
    )
    if result.returncode == 0:
        return
    stderr = result.stderr.lower()
    if "alreadyexists" in stderr or "already exists" in stderr:
        return
    raise RuntimeError(
        f"Failed to create service account {namespace}/{name}\n"
        f"stdout: {_redact(result.stdout)}\n"
        f"stderr: {_redact(result.stderr)}"
    )


def delete_serviceaccount(name: str, namespace: str) -> None:
    _run_oc_command(
        ["delete", "serviceaccount", name, "-n", namespace, "--ignore-not-found=true"],
        timeout=30,
        check=True,
    )


def create_sa_token(
    service_account: str,
    namespace: str | None = None,
    audience: str = "langgraph-react-agent",
    duration: str = "15m",
) -> str:
    """Create a short-lived SA token via `oc create token`."""
    cmd = [
        "create",
        "token",
        service_account,
        f"--audience={audience}",
        f"--duration={duration}",
    ]
    if namespace:
        cmd.extend(["-n", namespace])
    result = _run_oc_command(cmd, timeout=30, check=True)
    return result.stdout.strip()


def chat_completion_request(
    base_url: str,
    messages: list[dict[str, str]],
    *,
    headers: dict[str, str] | None = None,
    verify_tls: bool = False,
    timeout: float = 60.0,
) -> httpx.Response:
    with httpx.Client(verify=verify_tls, timeout=timeout) as client:
        return client.post(
            f"{base_url}/chat/completions",
            json={"messages": messages},
            headers=headers,
        )


def get_guardrails_service_url(
    cr_name: str,
    namespace: str,
    *,
    with_v1_suffix: bool = True,
) -> str:
    base = f"http://{cr_name}.{namespace}.svc.cluster.local"
    return f"{base}/v1" if with_v1_suffix else base


def get_logs(resource: str, namespace: str, *, container: str | None = None) -> str:
    """Return `oc logs` output for a pod or workload (e.g. ``deploy/<name>``)."""
    cmd = ["logs", resource, "-n", namespace]
    if container:
        cmd.extend(["-c", container])
    return _run_oc_command(cmd).stdout


def get_route(agent_name: str, namespace: str | None = None) -> str:
    cmd = [
        "oc",
        "get",
        "route",
        agent_name,
        "-o",
        "jsonpath={.spec.host}",
    ]
    if namespace:
        cmd.extend(["-n", namespace])

    result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    host = result.stdout.strip()

    if result.returncode != 0 or not host:
        raise RouteNotFoundError(agent_name, stderr=result.stderr.strip())

    return f"https://{host}"


OcRunner = Callable[[list[str]], subprocess.CompletedProcess[str]]

_DIAG_MAX_PODS = 3
_DIAG_MAX_EVENTS = 20
_K8S_WORD = re.compile(r"[A-Za-z0-9]{1,64}")
_K8S_TIME = re.compile(r"[0-9T:.Z+-]{1,40}")
_HOSTNAME = re.compile(r"[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?")


def _oc_best_effort(args: list[str]) -> subprocess.CompletedProcess[str]:
    return _run_oc_command(args, timeout=30, check=False)


def _k8s_reason(value: object) -> str:
    # Reasons are CamelCase words set by Kubernetes; anything else is withheld
    # whole rather than stripped, so no fragment of free text survives.
    text = str(value)
    return text if _K8S_WORD.fullmatch(text) else "nonstandard"


def _event_lines(pod_name: str, events: list, max_events: int) -> list[str]:
    """Type, reason, count and last time per event; never message or note."""

    def when(ev: dict) -> str:
        # events.k8s.io events (e.g. FailedScheduling) may leave lastTimestamp
        # null; their latest time is series.lastObservedTime, eventTime the first.
        return str(
            ev.get("lastTimestamp")
            or (ev.get("series") or {}).get("lastObservedTime")
            or ev.get("eventTime")
            or ""
        )

    lines = []
    for ev in sorted((e for e in events if isinstance(e, dict)), key=when)[
        -max_events:
    ]:
        count = ev.get("count") or (ev.get("series") or {}).get("count") or 1
        last = when(ev)
        lines.append(
            f"{pod_name} event: type={_k8s_reason(ev.get('type', ''))}"
            f" reason={_k8s_reason(ev.get('reason', ''))}"
            f" count={int(count)}"
            f" last={last if _K8S_TIME.fullmatch(last) else 'unknown'}"
        )
    return lines


def _pod_line(pod: dict) -> str:
    """Name, phase, ready/total containers, total restarts and an allowlisted node."""
    status = pod.get("status", {})
    statuses = status.get("containerStatuses", [])
    total = len(pod.get("spec", {}).get("containers", [])) or len(statuses)
    ready = sum(1 for cs in statuses if cs.get("ready") is True)
    restarts = sum(int(cs.get("restartCount", 0)) for cs in statuses)
    line = (
        f"pod {pod.get('metadata', {}).get('name', '')}"
        f" phase={_k8s_reason(status.get('phase', ''))}"
        f" ready={ready}/{total} restarts={restarts}"
    )
    node = str(pod.get("spec", {}).get("nodeName", ""))
    if _HOSTNAME.fullmatch(node):
        line += f" node={node}"
    return line


def _container_status_lines(pod: dict) -> list[str]:
    """One line per container from structured status fields only.

    Reads ready, restartCount, and state/lastState reasons and exit codes.
    Never reads message, env, args, annotations or other free text.
    """
    pod_name = pod.get("metadata", {}).get("name", "")
    status = pod.get("status", {})
    lines = []
    for cs in status.get("initContainerStatuses", []) + status.get(
        "containerStatuses", []
    ):
        parts = [
            f"{pod_name}/{cs.get('name', '')}",
            f"ready={bool(cs.get('ready'))}",
            f"restarts={int(cs.get('restartCount', 0))}",
        ]
        state = cs.get("state", {})
        waiting = state.get("waiting")
        if waiting:
            parts.append(f"waiting={_k8s_reason(waiting.get('reason', ''))}")
        for label, term in (
            ("terminated", state.get("terminated")),
            ("last_terminated", cs.get("lastState", {}).get("terminated")),
        ):
            if term:
                parts.append(
                    f"{label}={_k8s_reason(term.get('reason', ''))}"
                    f"(exit {int(term.get('exitCode', 0))})"
                )
        lines.append(" ".join(parts))
    return lines


def _pod_ready(pod: dict) -> bool:
    for cond in pod.get("status", {}).get("conditions", []):
        if cond.get("type") == "Ready":
            return cond.get("status") == "True"
    return False


def collect_health_diagnostics(
    url: str,
    *,
    runner: OcRunner | None = None,
) -> str:
    """Best-effort pod status, container states and events behind a route URL.

    Resolves the URL's host to a route in the current project, the route to its
    service, and the service selector to pods. Each `oc` call may fail without
    stopping the rest. CI logs are public, so no free text is printed: no
    container logs, no `oc describe` or `-o wide` table, no messages, env,
    args or annotations, and a failed command shows only its subcommand and
    exit code or exception type. Pods, containers and events come from
    structured fields only (allowlisted reasons, counts, exit codes,
    timestamps), and the whole report is redacted as a safety net.
    """
    run = runner or _oc_best_effort
    # Print only the parsed hostname, and only when it is a plain hostname: the
    # URL may carry userinfo, signed query params or opaque path segments.
    try:
        host = urlparse(url).hostname
    except ValueError:
        host = None
    host_label = host if host and _HOSTNAME.fullmatch(host) else "nonstandard"
    out: list[str] = [f"==== Health check diagnostics for host={host_label} ===="]

    def report() -> str:
        return _redact("\n".join(out))

    def oc(args: list[str]) -> str | None:
        # On failure print only the subcommand and exit code or exception type:
        # stderr and exception messages are free text.
        name = f"oc {' '.join(args[:2])}"
        try:
            result = run(args)
        except Exception as exc:  # noqa: BLE001 -- diagnostics must not raise
            out.append(f"{name}: failed ({type(exc).__name__})")
            return None
        if result.returncode != 0:
            out.append(f"{name}: failed (exit {result.returncode})")
            return None
        return result.stdout

    def as_json(text: str | None) -> dict:
        try:
            data = json.loads(text) if text else {}
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    try:
        # A failed lookup has already printed its "failed" line; stop there
        # rather than report it as an empty result.
        routes_out = oc(["get", "routes", "-o", "json"])
        if routes_out is None:
            return report()
        routes = as_json(routes_out).get("items", [])
        service = next(
            (
                r.get("spec", {}).get("to", {}).get("name")
                for r in routes
                if r.get("spec", {}).get("host") == host
            ),
            None,
        )
        if not service:
            out.append(f"No route in the current project serves host={host_label}.")
            return report()

        # Checked before use: a value like "--token=..." would be read as an oc flag.
        if not _HOSTNAME.fullmatch(service):
            out.append("Service nonstandard is not a plain DNS name; not looked up.")
            return report()
        svc_out = oc(["get", "service", service, "-o", "json"])
        if svc_out is None:
            return report()
        svc = as_json(svc_out)
        selector = svc.get("spec", {}).get("selector") or {}
        if not selector:
            out.append(f"Service {service} has no pod selector.")
            return report()
        label = ",".join(f"{k}={v}" for k, v in sorted(selector.items()))

        pods = as_json(oc(["get", "pods", "-l", label, "-o", "json"])).get("items", [])
        for pod in pods[:_DIAG_MAX_PODS]:
            name = pod.get("metadata", {}).get("name", "")
            out.append(_pod_line(pod))
            if not _pod_ready(pod):
                selector = f"involvedObject.kind=Pod,involvedObject.name={name}"
                events = as_json(
                    oc(["get", "events", "--field-selector", selector, "-o", "json"])
                ).get("items", [])
                out.extend(_event_lines(name, events, _DIAG_MAX_EVENTS))
            out.extend(_container_status_lines(pod))
    except Exception as exc:  # noqa: BLE001 -- diagnostics must not raise
        out.append(f"(diagnostics aborted: {type(exc).__name__})")
    return report()


def health_check(
    url: str,
    retries: int = 12,
    backoff: float = 5.0,
    verify_tls: bool = False,
) -> dict:
    """GET `url` until it returns 2xx; raise HealthCheckError otherwise.

    When a retried check gives up, prints pod status and events behind
    the route to stderr first (see collect_health_diagnostics). Single-shot
    probes (retries=1) skip that, since callers poll them in a loop.
    """
    last_exc: Exception | None = None

    with httpx.Client(verify=verify_tls, timeout=10.0) as client:
        for attempt in range(retries):
            try:
                resp = client.get(url)
                resp.raise_for_status()
                return resp.json()
            except (
                httpx.HTTPStatusError,
                httpx.ConnectError,
                httpx.TimeoutException,
            ) as exc:
                last_exc = exc
                if attempt == retries - 1:
                    break
                wait = min(backoff * (2**attempt), 15.0)
                logger.info(
                    "Health check attempt %d/%d failed, retrying in %.1fs: %s",
                    attempt + 1,
                    retries,
                    wait,
                    exc,
                )
                time.sleep(wait)

    if retries > 1:
        try:
            print(collect_health_diagnostics(url), file=sys.stderr, flush=True)
        except Exception:  # noqa: BLE001 -- never mask the health-check failure
            logger.warning("Could not collect health-check diagnostics", exc_info=True)
    raise HealthCheckError(url, retries) from last_exc
