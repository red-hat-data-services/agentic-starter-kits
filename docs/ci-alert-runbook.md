# CI Alert Runbook

## Scope

This runbook covers the shared-branch CI Slack alerts for
`agentic-starter-kits`.

| Workflow | Canonicality | Severity fingerprint | Qualifying events |
| --- | --- | --- | --- |
| `Code Quality` | Non-canonical supporting signal | None yet | `push` on `main`, `workflow_dispatch` on `main` |
| `Agent Tests` | Non-canonical supporting signal | None yet | `push` on `main`, `workflow_dispatch` on `main` |
| `Inner Loop Gating` | Canonical | `QG7` | `push` on `main` when matching eval/behavioral paths change, `workflow_dispatch` on `main` |
| `QG1: Cluster Readiness` | Canonical | `QG1` | `schedule`, `workflow_dispatch` on `main` |
| `QG2: Platform Readiness` | Canonical | `QG2` | `schedule`, `workflow_dispatch` on `main` |
| `Quality Gates Pipeline` | Canonical | `QG1` / `QG2` / `QG4` / `QG7` | `schedule`, `workflow_dispatch` on `main` |
| `QG4: Agent Deployment Integration Tests` | Canonical | `QG4` | `workflow_dispatch` on `main` |

`agent-deployment-test.yaml` is manual-only (no `schedule` trigger) — nightly
QG4 alerting comes from `Quality Gates Pipeline`. `agent-deployment-test.yaml`
only alerts when someone runs it by hand on `main`.

## Routing and Ownership

- **Route:** repository secret `SLACK_WEBHOOK_URL`
- **Accountable owner group:** `@aaet-tooling-experience`
- **Human handling model:** `notify-only`

## QG2 Cluster Access Requirements

`QG2: Platform Readiness` authenticates via the `OC_TOKEN` secret through
`.github/actions/setup-cluster` only as a bootstrap identity, then mints a
short-lived token for the dedicated `qg2-readiness` service account in
`ci-testing` before the checker runs. That dedicated identity needs
cluster-wide (not just namespace-scoped) read access to `deployments`,
`clusterserviceversions` (`csv`), and `datasciencecluster` — QG2 lists
`datasciencecluster` and the KServe-labeled `deployment` cluster-wide
(`-A`) to distinguish a genuinely absent resource from an RBAC error, so a
token scoped to a single namespace will misreport as `oc_command`/`Forbidden`
failures instead of clean
`operator_health`/`kserve_controller`/`datasciencecluster_ready` results.
The bootstrap `github-actions` service account only needs permission to
mint `serviceaccounts/token` in `ci-testing`.

## Dedupe and Timing Semantics

- One Slack alert is emitted per qualifying workflow run.
- The alert is emitted after the workflow conclusion is known.
- Matrix failures are aggregated into one workflow-level alert with a failed-job list,
  except `Quality Gates Pipeline`, which instead shows a QG1/QG2/QG4/QG7 gate-status
  line plus a per-agent QG4/QG7 pass-fail matrix in place of the generic job list.
- If the GitHub jobs API lookup fails, the alert still sends without job detail
  (not applicable to `Quality Gates Pipeline`, which does not query that API).

## Severity Interpretation

- `QG1` is the highest current action priority because lower-numbered canonical
  QGs outrank higher-numbered ones.
- `QG2` is the next current canonical priority and should be triaged after
  `QG1` but ahead of `QG4`, `QG7`, and supporting signals.
- `QG4` is the next current canonical priority and should be triaged after
  `QG1` and `QG2` but ahead of `QG7` and supporting signals.
- `QG7` is the next current canonical priority and should be triaged after
  `QG4` but ahead of supporting signals.
- `Code Quality` and `Agent Tests` are supporting signals without canonical
  fingerprints yet; treat them as operationally important but lower urgency
  unless the failure is novel, repeated, or blocks shared-branch progress.

## Non-alert Cases

The current implementation does not send a team Slack alert for:

- `pull_request` runs
- `workflow_dispatch` runs on non-`main` branches
- successful workflow runs

If one of these runs fails, responders should expect no Slack message and
should inspect the GitHub Actions run directly.

## SLA Path

1. A qualifying shared-branch workflow run fails.
2. The repository posts one alert into the shared CI Slack destination.
3. The alert should arrive within 5 minutes of workflow conclusion.
4. The responder opens the workflow run first, then the CI dashboard.
5. The responder follows the validation and triage guidance in this runbook.

## Responder Checklist

1. Open the workflow run link from Slack and confirm the run is a qualifying
   shared-branch failure.
2. Review the failed-job list in Slack (or, for `Quality Gates Pipeline`, the
   gate-status and per-agent matrix); if it is missing, use the workflow run
   page because the alert may have sent without job detail.
3. Use the workflow logs to decide whether the failure is transient, already
   known, or a new defect.
4. Open the CI health dashboard to check whether the same workflow or related
   shared-branch signals are already failing.
5. Prioritize follow-up using the severity interpretation in this runbook and
   the proposed team SLA table below.
6. Route the follow-up through the normal team remediation or backlog path
   because this MVP remains `notify-only`.

### Deployment health-check failures

When a `QG4` or `QG7` health check gives up after its retries
(`HealthCheckError`), the test prints a diagnostics report to stderr before it
fails. In `QG4` it appears under "Captured stderr call" for the failed test.
In `QG7` it appears in the `Deploy btest agents` step log, before the
behavioral tests run, because QG7 probes each agent while deploying it.
The report starts with `==== Health check diagnostics for host=<host> ====`.
It prints only the hostname from the health-check URL, never its scheme,
userinfo, port, path, query or fragment, and prints `host=nonstandard` when
the hostname is not a plain lowercase DNS name. It then holds, for up to three
pods behind the route:

- one line per pod: name, phase, ready containers out of the total, total
  restarts, and the scheduled node (`spec.nodeName`) when it is a plain
  hostname, for example
  `pod pod-a phase=Running ready=0/1 restarts=3 node=worker-1.example.com`
- one line per container: ready, restart count, waiting reason, and the
  reason and exit code of the current and last termination, for example
  `pod-a/agent ready=False restarts=3 waiting=CrashLoopBackOff last_terminated=Error(exit 1)`
- for each pod that is not ready, its last 20 events as type, reason, count
  and last time, for example
  `pod-a event: type=Warning reason=BackOff count=5 last=2026-12-14T03:00:00Z`

It resolves the pods from the route host in the current project, then the
route's service, then the service's pod selector. A failed `oc` call prints
only its subcommand and exit code or exception type, never its output, for
example `oc get events: failed (exit 1)` or
`oc get routes: failed (FileNotFoundError)`. What happens next depends on the
call:

- route lookup: a failure prints only its `failed` line and ends collection;
  an agent served from another namespace or an external URL prints
  `No route in the current project serves host=<host>.` and ends collection
  before any pod lines
- service name: a route whose service name is not a plain lowercase DNS name
  prints `Service nonstandard is not a plain DNS name; not looked up.` and
  ends collection before any `oc get service` call
- service lookup: a failure prints only its `failed` line and ends
  collection; a service without a selector prints
  `Service <name> has no pod selector.` and ends collection before any pod
  lines
- pod lookup: a failure prints only its `failed` line, with no pod lines
- event lookup for a pod: a failure prints its `failed` line, and that pod's
  pod and container lines still print

If collection stops on an unexpected error, the report ends with
`(diagnostics aborted: <ExceptionType>)`. The original health-check error is
always the one raised.

This repository is public and so are its CI logs, so the report prints no
free text. It leaves out container logs, `oc describe` output, the
`oc get pods -o wide` table, `oc` stderr, exception messages, event and
termination messages, env, args and annotations. Every value comes from a
structured Kubernetes field: a phase, type or reason that is not a plain word
prints as `nonstandard`, a timestamp that does not look like one prints as
`unknown`, and a node name that is not a plain hostname is left out. The whole
report still goes through the secret redaction in `tests/integration/utils.py`
as a safety net.

To see the application error, the event messages or why an `oc` call failed,
someone with access to the `ci-testing` namespace runs these, using the pod
and container names from the report:

```bash
# event messages and the full pod description
oc describe pod <pod> -n ci-testing
oc get events -n ci-testing --field-selector involvedObject.name=<pod>
# application logs, and the crash that caused the last restart
oc logs <pod> -c <container> -n ci-testing --tail=200
oc logs <pod> -c <container> -n ci-testing --previous --tail=200
```

## Proposed Team SLA (discussion item)

| Severity bucket | Current signal mapping | Proposed acknowledgement window | Proposed triage target |
| --- | --- | --- | --- |
| Highest current priority | `QG1` | Within 1 business hour | Same business day |
| Next current priority | `QG2` | Within 1 business hour | Same business day |
| Next current priority | `QG4` | Within 1 business hour | Same business day |
| Next current priority | `QG7` | Within 4 business hours | Next business half-day |
| Supporting signals | `Code Quality`, `Agent Tests` | By next business day | Next business day or convert to backlog follow-up if duplicate |

## Validation Evidence

- Current evidence snapshot: [CI Alert Validation Report](./ci-alert-validation-report.md)
- The report records the exact `main` run IDs and observed notify-job timings
  used to validate this runbook.
