from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

import httpx
import pytest

from integration import utils as integration_utils

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(
    ("test_file", "expected_agent_dir"),
    [
        (
            "agents/langgraph/templates/react_agent/tests/integration/test_deployment.py",
            "agents/langgraph/templates/react_agent",
        ),
        (
            "agents/langgraph/templates/react_agent/tests/integration/test_auth.py",
            "agents/langgraph/templates/react_agent",
        ),
        (
            "agents/langgraph/templates/human_in_the_loop/tests/integration/test_deployment.py",
            "agents/langgraph/templates/human_in_the_loop",
        ),
        (
            "agents/langgraph/templates/agentic_rag/tests/integration/conftest.py",
            "agents/langgraph/templates/agentic_rag",
        ),
        (
            "agents/google/templates/adk/tests/integration/test_deployment.py",
            "agents/google/templates/adk",
        ),
        (
            "agents/crewai/templates/websearch_agent/tests/integration/test_deployment.py",
            "agents/crewai/templates/websearch_agent",
        ),
    ],
)
def test_resolve_agent_dir_returns_agent_root(test_file: str, expected_agent_dir: str):
    resolved = integration_utils.resolve_agent_dir(REPO_ROOT / test_file)

    assert resolved == REPO_ROOT / expected_agent_dir


def test_resolve_agent_dir_rejects_non_agent_paths():
    with pytest.raises(FileNotFoundError, match="agent.yaml"):
        integration_utils.resolve_agent_dir(REPO_ROOT / "tests/integration/conftest.py")


# ---------------------------------------------------------------------------
# Health-check diagnostics
# ---------------------------------------------------------------------------

_HOST = "agent-ci-testing.apps.example.com"
_URL = f"https://{_HOST}/health"
_ROUTES = {
    "items": [
        {"spec": {"host": "other.apps.example.com", "to": {"name": "other"}}},
        {"spec": {"host": _HOST, "to": {"name": "agent-svc"}}},
    ]
}
_SERVICE = {"spec": {"selector": {"app": "agent", "tier": "web"}}}


def _pod(name: str, *, ready: bool, restarts: int) -> dict:
    container_status: dict = {
        "name": "agent",
        "ready": ready,
        "restartCount": restarts,
        "state": {"running": {}},
    }
    if not ready:
        container_status["state"] = {
            "waiting": {
                "reason": "CrashLoopBackOff",
                "message": "back-off; dsn=postgresql://app:fake-waiting-secret@db",
            }
        }
        container_status["lastState"] = {
            "terminated": {
                "reason": "Error",
                "exitCode": 1,
                "message": "FATAL password=fake-termination-secret",
            }
        }
    return {
        "metadata": {
            "name": name,
            "annotations": {"note": "fake-annotation-secret"},
        },
        "spec": {
            "nodeName": "worker-1.example.com",
            "containers": [
                {
                    "name": "agent",
                    "args": ["--token", "fake-args-secret"],
                    "env": [{"name": "POSTGRES_PASSWORD", "value": "fake-env-secret"}],
                }
            ],
        },
        "status": {
            "phase": "Running",
            "conditions": [{"type": "Ready", "status": "True" if ready else "False"}],
            "containerStatuses": [container_status],
        },
    }


def _event(reason: str, *, count: int = 1, last: str = "2026-12-14T03:00:00Z") -> dict:
    return {
        "type": "Warning",
        "reason": reason,
        "count": count,
        "lastTimestamp": last,
        "message": "probe failed: GET /health --token fake-event-token",
        "note": "fake-event-note",
        "involvedObject": {"kind": "Pod", "name": "pod-a"},
    }


_EVENTS = {"items": [_event("BackOff", count=5)]}
_EVENTS_CMD = (
    "get events --field-selector involvedObject.kind=Pod,involvedObject.name=pod-a"
    " -o json"
)


def _done(stdout: str = "", returncode: int = 0, stderr: str = ""):
    return subprocess.CompletedProcess([], returncode, stdout, stderr)


class _FakeOc:
    """Answers `oc` calls by command prefix; records every call."""

    def __init__(self, answers: dict[str, object]):
        self.answers = answers
        self.calls: list[str] = []

    def __call__(self, args: list[str]):
        cmd = " ".join(args)
        self.calls.append(cmd)
        for prefix in sorted(self.answers, key=len, reverse=True):
            if cmd == prefix or cmd.startswith(prefix + " "):
                answer = self.answers[prefix]
                if isinstance(answer, BaseException):
                    raise answer
                return answer
        return _done(returncode=1, stderr=f"unexpected: {cmd}")


def _answers(**overrides) -> dict[str, object]:
    answers: dict[str, object] = {
        "get routes -o json": _done(json.dumps(_ROUTES)),
        "get service agent-svc -o json": _done(json.dumps(_SERVICE)),
        "get pods -l app=agent,tier=web -o json": _done(
            json.dumps({"items": [_pod("pod-a", ready=False, restarts=3)]})
        ),
        _EVENTS_CMD: _done(json.dumps(_EVENTS)),
    }
    answers.update(overrides)
    return answers


def test_diagnostics_runs_expected_oc_commands_and_reports_them():
    fake = _FakeOc(_answers())

    report = integration_utils.collect_health_diagnostics(_URL, runner=fake)

    assert fake.calls == [
        "get routes -o json",
        "get service agent-svc -o json",
        "get pods -l app=agent,tier=web -o json",
        _EVENTS_CMD,
    ]
    assert (
        "pod pod-a phase=Running ready=0/1 restarts=3 node=worker-1.example.com"
    ) in report
    assert (
        "pod-a event: type=Warning reason=BackOff count=5 last=2026-12-14T03:00:00Z"
    ) in report
    assert (
        "pod-a/agent ready=False restarts=3 waiting=CrashLoopBackOff "
        "last_terminated=Error(exit 1)"
    ) in report


def test_diagnostics_never_reads_logs_or_free_text_pod_fields():
    fake = _FakeOc(_answers())

    report = integration_utils.collect_health_diagnostics(_URL, runner=fake)

    assert not [c for c in fake.calls if c.startswith("logs")]
    for leaked in (
        "fake-termination-secret",
        "fake-waiting-secret",
        "fake-annotation-secret",
        "fake-args-secret",
        "fake-env-secret",
        "FATAL",
    ):
        assert leaked not in report


def test_diagnostics_reports_current_terminated_state():
    pod = _pod("pod-a", ready=False, restarts=1)
    pod["status"]["containerStatuses"][0]["state"] = {
        "terminated": {"reason": "OOMKilled", "exitCode": 137, "message": "fake-msg"}
    }
    fake = _FakeOc(
        _answers(
            **{
                "get pods -l app=agent,tier=web -o json": _done(
                    json.dumps({"items": [pod]})
                )
            }
        )
    )

    report = integration_utils.collect_health_diagnostics(_URL, runner=fake)

    assert "terminated=OOMKilled(exit 137)" in report
    assert "fake-msg" not in report


def test_diagnostics_skips_events_for_healthy_pod():
    fake = _FakeOc(
        _answers(
            **{
                "get pods -l app=agent,tier=web -o json": _done(
                    json.dumps({"items": [_pod("pod-a", ready=True, restarts=0)]})
                )
            }
        )
    )

    report = integration_utils.collect_health_diagnostics(_URL, runner=fake)

    assert _EVENTS_CMD not in fake.calls
    assert "pod-a/agent ready=True restarts=0" in report


def test_failed_command_prints_only_subcommand_and_exit_code():
    fake = _FakeOc(
        _answers(
            **{
                _EVENTS_CMD: _done(
                    returncode=1,
                    stderr="error: forbidden; retry with --token fake-stderr-secret",
                ),
            }
        )
    )

    report = integration_utils.collect_health_diagnostics(_URL, runner=fake)

    assert "oc get events: failed (exit 1)" in report
    assert "fake-stderr-secret" not in report
    assert "forbidden" not in report
    assert "pod-a/agent ready=False restarts=3" in report


def test_raising_command_prints_only_exception_type():
    fake = _FakeOc(
        _answers(**{_EVENTS_CMD: FileNotFoundError("oc --token fake-exc-secret")})
    )

    report = integration_utils.collect_health_diagnostics(_URL, runner=fake)

    assert "oc get events: failed (FileNotFoundError)" in report
    assert "fake-exc-secret" not in report
    assert "pod-a/agent ready=False restarts=3" in report


def test_aborted_diagnostics_print_only_exception_type():
    pod = _pod("pod-a", ready=False, restarts=3)
    pod["status"]["containerStatuses"][0]["restartCount"] = "fake-abort-secret"
    fake = _FakeOc(
        _answers(
            **{
                "get pods -l app=agent,tier=web -o json": _done(
                    json.dumps({"items": [pod]})
                )
            }
        )
    )

    report = integration_utils.collect_health_diagnostics(_URL, runner=fake)

    assert "(diagnostics aborted: ValueError)" in report
    assert "fake-abort-secret" not in report


def test_pod_line_withholds_nonstandard_phase_reason_and_node():
    pod = _pod("pod-a", ready=False, restarts=3)
    pod["status"]["phase"] = "Running --token fake-phase-secret"
    pod["spec"]["nodeName"] = "Node_With fake-node-secret"
    pod["status"]["containerStatuses"][0]["state"]["waiting"]["reason"] = (
        "CrashLoopBackOff --token fake-reason-secret"
    )
    fake = _FakeOc(
        _answers(
            **{
                "get pods -l app=agent,tier=web -o json": _done(
                    json.dumps({"items": [pod]})
                )
            }
        )
    )

    report = integration_utils.collect_health_diagnostics(_URL, runner=fake)

    assert "pod pod-a phase=nonstandard ready=0/1 restarts=3\n" in report + "\n"
    assert "waiting=nonstandard" in report
    for leaked in ("fake-phase-secret", "fake-node-secret", "fake-reason-secret"):
        assert leaked not in report


@pytest.mark.parametrize("name", ["svc\n::error::x", "--token=fake-flag-secret"])
def test_diagnostics_never_passes_invalid_service_name_to_oc(name: str):
    routes = {"items": [{"spec": {"host": _HOST, "to": {"name": name}}}]}
    fake = _FakeOc(_answers(**{"get routes -o json": _done(json.dumps(routes))}))

    report = integration_utils.collect_health_diagnostics(_URL, runner=fake)

    assert fake.calls == ["get routes -o json"]
    assert "Service nonstandard is not a plain DNS name; not looked up." in report
    assert "::error::" not in report
    assert "fake-flag-secret" not in report


def test_diagnostics_names_ending_in_secret_words_keep_their_fields():
    pod = _pod("vault-token", ready=True, restarts=0)
    pod["status"]["containerStatuses"][0]["name"] = "db-password"
    fake = _FakeOc(
        _answers(
            **{
                "get pods -l app=agent,tier=web -o json": _done(
                    json.dumps({"items": [pod]})
                )
            }
        )
    )

    report = integration_utils.collect_health_diagnostics(_URL, runner=fake)

    assert "pod vault-token phase=Running ready=1/1 restarts=0" in report
    assert "vault-token/db-password ready=True restarts=0" in report
    assert "REDACTED" not in report


@pytest.mark.parametrize(
    ("failing", "calls"),
    [
        ("get routes -o json", ["get routes -o json"]),
        (
            "get service agent-svc -o json",
            ["get routes -o json", "get service agent-svc -o json"],
        ),
    ],
)
def test_failed_route_or_service_lookup_is_not_reported_as_empty(failing, calls):
    fake = _FakeOc(
        _answers(**{failing: _done(returncode=1, stderr="Forbidden: fake-rbac")})
    )

    report = integration_utils.collect_health_diagnostics(_URL, runner=fake)

    assert fake.calls == calls
    assert (
        report.splitlines()[-1]
        == f"oc {' '.join(failing.split()[:2])}: failed (exit 1)"
    )
    assert "No route in the current project" not in report
    assert "has no pod selector" not in report
    assert "fake-rbac" not in report


def test_diagnostics_stops_cleanly_when_no_route_matches_host():
    fake = _FakeOc(_answers())

    report = integration_utils.collect_health_diagnostics(
        "https://external.example.com/health_check", runner=fake
    )

    assert fake.calls == ["get routes -o json"]
    assert "No route in the current project serves host=external.example.com." in report


def test_diagnostics_never_calls_describe_or_prints_event_free_text():
    tricky = _event("Unhealthy")
    tricky["message"] = "Events:\nPOSTGRES_PASSWORD: fake-describe-secret"
    tricky["reason"] = "Unhealthy --token fake-reason-token"
    tricky["lastTimestamp"] = "2026 fake-time-secret"
    events = {"items": [_event("BackOff"), tricky]}
    fake = _FakeOc(_answers(**{_EVENTS_CMD: _done(json.dumps(events))}))

    report = integration_utils.collect_health_diagnostics(_URL, runner=fake)

    assert not [c for c in fake.calls if c.startswith("describe")]
    for leaked in (
        "fake-event-token",
        "--token",
        "fake-event-note",
        "fake-describe-secret",
        "fake-reason-token",
        "fake-time-secret",
        "probe failed",
    ):
        assert leaked not in report
    assert "fakereasontoken" not in report
    assert "reason=nonstandard" in report
    assert "last=unknown" in report


def test_diagnostics_keeps_last_events_by_timestamp():
    events = {
        "items": [
            _event(f"R{i:03d}", last=f"2026-12-14T03:{i // 60:02d}:{i % 60:02d}Z")
            for i in reversed(range(50))
        ]
    }
    fake = _FakeOc(_answers(**{_EVENTS_CMD: _done(json.dumps(events))}))

    report = integration_utils.collect_health_diagnostics(_URL, runner=fake)

    assert "reason=R049" in report
    assert "reason=R030" in report
    assert "reason=R029" not in report
    assert report.index("reason=R030") < report.index("reason=R049")


def test_diagnostics_uses_series_last_observed_time_for_new_style_events():
    old = _event("Old", last="2026-12-14T03:00:00Z")
    series = _event("FailedScheduling", count=1)
    series.update(
        lastTimestamp=None,
        eventTime="2026-12-14T01:00:00.000000Z",
        count=None,
        series={"count": 7, "lastObservedTime": "2026-12-14T05:00:00.000000Z"},
    )
    events = {"items": [series, old]}
    fake = _FakeOc(_answers(**{_EVENTS_CMD: _done(json.dumps(events))}))

    report = integration_utils.collect_health_diagnostics(_URL, runner=fake)

    assert (
        "pod-a event: type=Warning reason=FailedScheduling count=7"
        " last=2026-12-14T05:00:00.000000Z"
    ) in report
    assert report.index("reason=Old") < report.index("reason=FailedScheduling")


def _failing_client(monkeypatch, status: int = 503):
    real_client = httpx.Client
    transport = httpx.MockTransport(lambda request: httpx.Response(status))
    monkeypatch.setattr(
        integration_utils.httpx,
        "Client",
        lambda **kwargs: real_client(transport=transport),
    )
    monkeypatch.setattr(integration_utils.time, "sleep", lambda _s: None)


def test_health_check_prints_diagnostics_and_keeps_original_error(monkeypatch, capsys):
    _failing_client(monkeypatch)
    seen: list[str] = []

    def fake_collect(url, **_kwargs):
        seen.append(url)
        return "DIAG-REPORT"

    monkeypatch.setattr(integration_utils, "collect_health_diagnostics", fake_collect)

    with pytest.raises(integration_utils.HealthCheckError) as excinfo:
        integration_utils.health_check(_URL, retries=2, backoff=0)

    assert seen == [_URL]
    assert "DIAG-REPORT" in capsys.readouterr().err
    assert isinstance(excinfo.value.__cause__, httpx.HTTPStatusError)


def test_health_check_diagnostics_failure_does_not_mask_error(monkeypatch):
    _failing_client(monkeypatch)

    def broken_collect(url, **_kwargs):
        raise RuntimeError("diagnostics exploded")

    monkeypatch.setattr(integration_utils, "collect_health_diagnostics", broken_collect)

    with pytest.raises(integration_utils.HealthCheckError):
        integration_utils.health_check(_URL, retries=2, backoff=0)


def test_health_check_single_probe_skips_diagnostics(monkeypatch):
    _failing_client(monkeypatch)
    seen: list[str] = []
    monkeypatch.setattr(
        integration_utils,
        "collect_health_diagnostics",
        lambda url, **_kw: seen.append(url) or "",
    )

    with pytest.raises(integration_utils.HealthCheckError):
        integration_utils.health_check(_URL, retries=1, backoff=0)

    assert seen == []


def test_diagnostics_redacts_whole_report():
    pod = _pod("pod-a", ready=False, restarts=3)
    pod["metadata"]["name"] = "api_key=fake-name-secret"
    fake = _FakeOc(
        _answers(
            **{
                "get pods -l app=agent,tier=web -o json": _done(
                    json.dumps({"items": [pod]})
                )
            }
        )
    )

    report = integration_utils.collect_health_diagnostics(_URL, runner=fake)

    assert "fake-name-secret" not in report


def test_diagnostics_header_prints_only_validated_host():
    report = integration_utils.collect_health_diagnostics(
        _URL, runner=_FakeOc(_answers())
    )

    assert report.splitlines()[0] == (
        f"==== Health check diagnostics for host={_HOST} ===="
    )
    assert "https://" not in report
    assert "/health" not in report


@pytest.mark.parametrize(
    ("url", "secret"),
    [
        (f"https://fake-user-secret@{_HOST}/health", "fake-user-secret"),
        (f"https://{_HOST}/health?sig=fake-sig-secret", "fake-sig-secret"),
        (f"https://{_HOST}/fake-path-secret/health_check", "fake-path-secret"),
        (f"https://{_HOST}/health#fake-fragment-secret", "fake-fragment-secret"),
        (f"https://u:fake-pass-secret@{_HOST}:8443/health", "fake-pass-secret"),
    ],
)
def test_diagnostics_never_prints_url_userinfo_path_query_or_fragment(url, secret):
    report = integration_utils.collect_health_diagnostics(
        url, runner=_FakeOc(_answers())
    )

    assert secret not in report
    assert f"host={_HOST}" in report


@pytest.mark.parametrize(
    "url",
    ["https://bad_host.example.com/health", "not a url", "https:///health"],
)
def test_diagnostics_prints_nonstandard_for_invalid_host(url):
    fake = _FakeOc(_answers())

    report = integration_utils.collect_health_diagnostics(url, runner=fake)

    assert "host=nonstandard" in report
    assert "bad_host" not in report


# ---------------------------------------------------------------------------
# Secret redaction
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("line", "secret"),
    [
        ("Authorization: Bearer fake-bearer-val", "fake-bearer-val"),
        ("authorization: basic ZmFrZTpiYXNpYw==", "ZmFrZTpiYXNpYw=="),
        ("retrying with Bearer fake-standalone-bearer", "fake-standalone-bearer"),
        ('headers={"Authorization": "Bearer fake-json-bearer"}', "fake-json-bearer"),
        ('{"api_key": "fake-key"}', "fake-key"),
        ("{'apikey': 'fake-apikey'}", "fake-apikey"),
        ('{"Token":"fake-token"}', "fake-token"),
        ("secret: fake-yaml-secret", "fake-yaml-secret"),
        ("  password: fake-yaml-pass", "fake-yaml-pass"),
        ("passwd=fake-passwd", "fake-passwd"),
        ("CLIENT_SECRET=fake-client-secret", "fake-client-secret"),
        ("aws access_key=fake-access-key", "fake-access-key"),
        ("OPENAI_API_KEY=fake-openai", "fake-openai"),
        ("mlflow_tracking_token: fake-mlflow", "fake-mlflow"),
        ("dsn=postgresql://app:fake-url-pass@db:5432/app", "fake-url-pass"),
        (
            "REDIS_URL=redis://:fake-empty-user-pass@redis:6379/0",
            "fake-empty-user-pass",
        ),
        ("cache at redis://:fake-bare-pass@redis:6379", "fake-bare-pass"),
        ("x" * 100 + "_password=fake-long-prefix", "fake-long-prefix"),
    ],
)
def test_redact_hides_common_secret_shapes_in_logs(line: str, secret: str):
    redacted = integration_utils._redact(line)

    assert secret not in redacted
    assert "REDACTED" in redacted


def test_redact_keeps_non_secret_text():
    line = "INFO connected to db host=postgres port=5432 tokens_used=12"

    assert integration_utils._redact(line) == line


def test_redact_keeps_digest_pinned_image_url_with_port():
    line = "pulling docker://registry.example:5000/org/img@sha256:abc"

    assert integration_utils._redact(line) == line


@pytest.mark.parametrize("chunk", ["a-", "a.", "://a:", "://a:a"])
def test_redact_is_fast_on_long_unbroken_tokens(chunk: str):
    text = chunk * (100_000 // len(chunk))

    start = time.perf_counter()
    integration_utils._redact(text)

    assert time.perf_counter() - start < 1.0
