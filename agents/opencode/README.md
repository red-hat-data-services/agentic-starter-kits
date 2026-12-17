# OpenCode on Red Hat OpenShift AI

Deploy [OpenCode](https://opencode.ai), an open-source terminal-based coding agent, on Red Hat OpenShift AI. OpenCode provides AI-assisted code generation, code review, and multi-file editing capabilities, powered by models served on the platform through vLLM or OGX inference backends.

## Table of Contents

- [Prerequisites](#prerequisites)
- [Quick Start](#quick-start)
- [Container Image and Variants](#container-image-and-variants)
- [Deployment Modes](#deployment-modes)
  - [Web Mode with OAuth](#web-mode-with-oauth)
  - [CLI Mode](#cli-mode)
  - [Custom Environment](#custom-environment)
  - [OpenShell Sandbox](#openshell-sandbox)
- [Configuration (Kustomize Deployment)](#configuration-kustomize-deployment)
  - [Small Model](#small-model)
  - [Session Persistence](#session-persistence)
  - [Skills Injection](#skills-injection)
  - [MCP Server Configuration](#mcp-server-configuration)
- [MLflow Tracing](#mlflow-tracing)
  - [Setup (Kustomize Deployment)](#setup-kustomize-deployment)
  - [Verify](#verify-tracing)
  - [View Traces](#view-traces)
  - [Key Notes](#key-notes)
  - [OpenShell + MLflow Tracing](#openshell--mlflow-tracing)
- [A2A Discovery](#a2a-discovery)
- [Security](#security)
- [Architecture](#architecture)
- [Image Reference](#image-reference)
- [Project Structure](#project-structure)
- [Related Resources](#related-resources)

---

## Prerequisites

- OpenShift 4.17+ cluster with `oc` CLI authenticated
- A model serving endpoint (vLLM, KServe, RHOAI model serving, or OGX) exposing an OpenAI-compatible API on a cluster-internal Service
- Block storage class (gp3-csi, managed-csi, thin-csi) for the workspace PVC

## Quick Start

The quick start deploys OpenCode in **web mode** using the pre-built container image with OAuth-secured browser access. No image build is required.

```bash
cd agents/opencode/deployment

# Edit manifests/kustomization.yaml — set BASE_URL, API_KEY, and MODEL_NAME
# (For production, use Sealed Secrets or External Secrets Operator instead of inline literals)
oc apply -k manifests/

oc -n opencode rollout status deployment/opencode-web
oc -n opencode get route opencode-web -o jsonpath='https://{.spec.host}{"\n"}'
```

Open the route URL in your browser. OpenShift OAuth handles authentication.

---

## Container Image and Variants

The quick start uses a **pre-built image** — no Containerfile or image build is needed. The Containerfiles in this kit are for extended variants that add capabilities on top of the base image.

| Variant | Image / Containerfile | Use when | Build required? |
|---------|----------------------|----------|-----------------|
| **Base (quick start)** | `quay.io/opendatahub/odh-opencode-rhel9:20260619-194847e` | Standard web or CLI deployment | No — pre-built |
| **MLflow tracing** | [`Containerfile.mlflow`](deployment/Containerfile.mlflow) | You need agent execution traces exported to MLflow | Yes |
| **A2A** | [`Containerfile.a2a`](deployment/Containerfile.a2a) | You want A2A agent card discovery (agent card available; task execution pending RHAIENG-5826) | Yes |
| **OpenShell sandbox** | [`Containerfile.openshell`](deployment/Containerfile.openshell) | Sandboxed experimentation inside an OpenShell gateway | Yes |

The base image is built from [opendatahub-io/opencode](https://github.com/opendatahub-io/opencode) (UBI 9 minimal, non-root, `restricted-v2` SCC). The MLflow and A2A Containerfiles extend this base. The OpenShell sandbox variant uses the Red Hat AI agentic OpenCode harness image (`quay.io/aipcc/base-images/agentic/opencode`), pinned by digest. MLflow tracing in an OpenShell sandbox uses the same image (see [OpenShell + MLflow Tracing](#openshell--mlflow-tracing)). They are separate because each variant has different runtime requirements and not all users need every capability.

### Building a Variant

```bash
cd agents/opencode/deployment

# MLflow tracing
podman build --platform linux/amd64 -t opencode-mlflow:latest -f Containerfile.mlflow .

# A2A
podman build --platform linux/amd64 -t opencode-a2a:latest -f Containerfile.a2a .

# OpenShell sandbox
podman build --platform linux/amd64 -t opencode-sandbox:latest -f Containerfile.openshell .
```

---

## Deployment Modes

The web, CLI, and custom environment modes use [Kustomize](https://kustomize.io/) with a shared base and per-mode overlays (the [OpenShell Sandbox](#openshell-sandbox) mode has its own deployment via Helm):

```text
deployment/manifests/          # Base: web mode with OAuth proxy
deployment/overlays/cli/       # Overlay: headless CLI mode (no OAuth, no Route)
deployment/overlays/example/   # Overlay: template for custom environments
deployment/overlays/mlflow-tracing/  # Overlay: MLflow tracing integration
```

Edit `manifests/kustomization.yaml` to configure the model endpoint, API key, model name, and storage class. Apply overlays with `oc apply -k overlays/<mode>`.

### Web Mode with OAuth

This is the default deployment mode, covered in the [Quick Start](#quick-start) above.

The web mode runs a two-container pod with an OAuth proxy sidecar for browser-based access. See [Architecture](#architecture) for details.

### CLI Mode

Headless deployment for interactive terminal sessions or CI pipelines. No OAuth proxy or Route is created.

```bash
cd agents/opencode/deployment

oc apply -k overlays/cli

oc -n opencode rollout status deployment/opencode-web
oc -n opencode exec -it deployment/opencode-web -c opencode-web -- opencode
```

#### Resuming Sessions (CLI Mode)

```bash
# List previous sessions
oc exec -n opencode deployment/opencode-web -c opencode-web -- opencode session list

# Resume the most recent session
oc exec -it -n opencode deployment/opencode-web -c opencode-web -- opencode --continue

# Resume a specific session
oc exec -it -n opencode deployment/opencode-web -c opencode-web -- opencode --session <session-id>
```

### Custom Environment

```bash
cd agents/opencode/deployment

cp -r overlays/example overlays/my-env
# Edit overlays/my-env/kustomization.yaml — namespace, model, storage class
oc apply -k overlays/my-env
```

### OpenShell Sandbox

[NVIDIA OpenShell](https://github.com/NVIDIA/OpenShell) is an open-source sandbox runtime for AI agents. It runs containers inside a policy-enforced isolation boundary with controlled network egress and filesystem constraints — think of it as a lightweight VM alternative where the OpenShell supervisor intercepts all I/O and enforces security policies.

This section walks through installing an OpenShell gateway on OpenShift via Helm, building the OpenCode sandbox image, creating a sandbox, and running OpenCode against a vLLM model endpoint.

> Tested on: OpenShell 0.1.11 (gateway and CLI), OpenShift 4.22, OpenCode 2.4.3 from the Red Hat AI agentic harness image (December 2026). Steps 4 to 7 (image build, sandbox create, policy update, OpenCode setup) were run on a gateway installed with the Step 2 chart values, and `opencode run` answered through an OpenShell provider for `api.openai.com`. Step 6's rules and Step 7's `vllm` provider were run against `api.openai.com` as a stand-in for vLLM: OpenCode sent `GET /health` and `POST /v1/chat/completions`, both allowed. A run against a vLLM endpoint is not yet recorded for this image.

#### What you'll set up

```text
┌─ Your namespace ──────────────────────────────────────────────┐
│                                                               │
│  openshell-0 (gateway)         opencode (sandbox pod)         │
│  ┌─────────────────────┐       ┌─────────────────────────┐   │
│  │ Manages sandbox      │──────▶│ OpenShell supervisor     │   │
│  │ lifecycle, auth,     │       │ (policy enforcement)    │   │
│  │ policy enforcement   │       │                         │   │
│  └─────────────────────┘       │ OpenCode (user sandbox)  │   │
│                                 │ ┌─────────────────────┐ │   │
│                                 │ │ opencode (harness)   │ │   │
│                                 │ │ connects to vLLM     │─┼───┼──▶ vLLM endpoint
│                                 │ └─────────────────────┘ │   │
│                                 └─────────────────────────┘   │
└───────────────────────────────────────────────────────────────┘
```

#### What `Containerfile.openshell` does

Uses the Red Hat AI agentic OpenCode harness image (`quay.io/aipcc/base-images/agentic/opencode`), pinned by digest. That image provides:

- OpenCode (MIT), Node.js 26 and git; the OpenCode binary is `/usr/local/bin/opencode`
- The `sandbox` user with home `/sandbox`, which OpenShell copies into the sandbox's workspace volume

`Containerfile.openshell` adds a default sandbox policy, [`policy.yaml`](deployment/policy.yaml), as `/etc/openshell/policy.yaml`. OpenShell uses it when the gateway supplies no policy for the sandbox; a gateway-wide or saved policy overrides it. Check what applies with `openshell policy get opencode --full`. It sets the same limits the shared base image did:

- Filesystem: `/usr`, `/lib`, `/proc`, `/etc`, `/app`, `/var/log` and `/dev/urandom` are read-only; `/sandbox`, `/workspace`, `/tmp`, `/var/tmp` and `/dev/null` are read-write
- Landlock: `best_effort`, so the filesystem limits apply where the kernel supports Landlock
- Network: no egress rules, so all egress is denied until you add one ([Step 6](#step-6-allow-egress-to-your-model-endpoint))
- Process: never root. The policy sets `run_as_user` and `run_as_group` to `sandbox` for Docker and Podman; the Kubernetes driver runs the agent as `sandbox` (on OpenShift, with a UID and GID from the namespace's range); `Containerfile.openshell` also ends with `USER sandbox`

Add your own layers between its `FROM` and `USER sandbox` lines, keeping `USER sandbox` last so Docker and Podman never run the sandbox as root. To move to a newer OpenCode, pick a tag from `quay.io/aipcc/base-images/agentic/opencode` and pin its digest.

#### Prerequisites

- OpenShift 4.19+ cluster with `oc` CLI authenticated (OpenShell needs a node kernel with Landlock)
- A CNI that enforces ingress and egress `NetworkPolicy` in the sandbox namespace (OpenShift's default OVN-Kubernetes does); without it, sandbox workloads can bypass the supervisor's network policy
- [Helm](https://helm.sh/) 3+ installed locally
- [OpenShell CLI](https://docs.nvidia.com/openshell/about/installation) installed locally (`openshell --version` should print `0.1.11` or later, matching the gateway)
- The Kubernetes Agent Sandbox CRD must be installed on the cluster. Verify with `oc get crd sandboxes.agents.x-k8s.io`. If not installed, follow the [upstream k8s sandbox operator](https://github.com/kubernetes-sigs/agent-sandbox) installation instructions
- A vLLM model serving endpoint reachable from within the cluster
- [jq](https://jqlang.org/) installed locally (Step 5 reads the sandbox phase with it)

#### Step 1: Create a namespace

```bash
oc new-project <your-namespace>
```

All subsequent commands assume you are working in this namespace.

#### Step 2: Install the OpenShell gateway via Helm

The remaining steps reference resources by name using the variable `OPENSHELL_NAME`. Set it before proceeding:

```bash
export OPENSHELL_NAME=openshell
```

```bash
helm install openshell oci://quay.io/ai-openshell/charts/openshell \
  --version 0.1.11 \
  --namespace <your-namespace> \
  --set podSecurityContext.fsGroup=null \
  --set securityContext.runAsUser=null \
  --set 'pkiInitJob.serverDnsNames[0]=localhost' \
  --set 'pkiInitJob.serverIpAddresses[0]=127.0.0.1'
```

The `pkiInitJob` values add `localhost` and `127.0.0.1` to the gateway's server certificate so the CLI can connect through the port-forward in Step 3. OpenShell 0.1 needs no `privileged` SCC on OpenShift: the driver runs the sandbox with a non-root UID and GID from the namespace's range.

Wait for the gateway to be ready:

```bash
oc rollout status statefulset/$OPENSHELL_NAME -n <your-namespace> --timeout=120s
```

#### Step 3: Connect the OpenShell CLI

The Helm chart auto-generates mTLS certificates for secure gateway communication. Extract them to your local machine:

```bash
(umask 077 && mkdir -p ~/.config/openshell/gateways/openshift/mtls)

oc -n <your-namespace> get secret openshell-client-tls \
  -o jsonpath='{.data.ca\.crt}' | base64 -d > ~/.config/openshell/gateways/openshift/mtls/ca.crt

oc -n <your-namespace> get secret openshell-client-tls \
  -o jsonpath='{.data.tls\.crt}' | base64 -d > ~/.config/openshell/gateways/openshift/mtls/tls.crt

(umask 077 && oc -n <your-namespace> get secret openshell-client-tls \
  -o jsonpath='{.data.tls\.key}' | base64 -d > ~/.config/openshell/gateways/openshift/mtls/tls.key)
```

Start a port-forward and register the gateway:

```bash
oc port-forward svc/$OPENSHELL_NAME 8080:8080 -n <your-namespace> &

openshell gateway add https://127.0.0.1:8080 --local --name openshift
```

Verify the connection:

```bash
openshell status
```

#### Step 4: Build the OpenCode sandbox image

The image must be built inside the cluster so the internal registry can serve it to sandbox pods:

```bash
cd agents/opencode/deployment

oc create imagestream opencode-sandbox -n <your-namespace>

cat <<'EOF' | oc apply -n <your-namespace> -f -
apiVersion: build.openshift.io/v1
kind: BuildConfig
metadata:
  name: opencode-sandbox
spec:
  output:
    to:
      kind: ImageStreamTag
      name: opencode-sandbox:latest
  source:
    type: Binary
  strategy:
    dockerStrategy:
      dockerfilePath: Containerfile.openshell
    type: Docker
EOF

oc start-build opencode-sandbox --from-dir=. --follow -n <your-namespace>
```

#### Step 5: Create a sandbox

```bash
openshell sandbox create \
  --name opencode \
  --detach \
  --from image-registry.openshift-image-registry.svc:5000/<your-namespace>/opencode-sandbox:latest \
  -- sleep infinity &&

# Wait up to 2 minutes for the sandbox to be Ready; stop if it fails
(
  for i in $(seq 60); do
    phase=$(openshell sandbox get opencode -o json | jq -r .phase)
    [ "$phase" = Ready ] && exit 0
    case "$phase" in *Error*|*Fail*) echo "sandbox opencode is $phase" >&2; exit 1 ;; esac
    sleep 2
  done
  echo "sandbox opencode is not Ready after 2 minutes" >&2; exit 1
) && openshell sandbox list
```

Check the policy that applies: the filesystem rules from the image's `policy.yaml` and, until Step 6, no `network_policies` unless your gateway or an attached provider adds some:

```bash
openshell policy get opencode --full
```

#### Step 6: Allow egress to your model endpoint

The sandbox policy denies all network egress by default. Allow the OpenCode binary to reach your vLLM endpoint with request inspection, so it can only read (`GET`, `HEAD`, `OPTIONS`) and send chat completions. OpenCode calls `GET /health` to discover the vLLM server and `POST /v1/chat/completions` to run the model; other write requests, such as vLLM's admin APIs, are denied. OpenShell 0.1.11 takes the endpoint and the extra allow rule as two updates:

```bash
openshell policy update opencode \
  --add-endpoint <vllm-service>.<vllm-namespace>.svc.cluster.local:<vllm-port>:read-only:rest:enforce \
  --binary /usr/local/bin/opencode \
  --rule-name model_endpoint --wait

openshell policy update opencode \
  --add-allow <vllm-service>.<vllm-namespace>.svc.cluster.local:<vllm-port>:POST:/v1/chat/completions \
  --binary /usr/local/bin/opencode \
  --rule-name model_endpoint --wait
```

`openshell logs opencode` shows each request as `ALLOWED` or `DENIED` with its method and path.

The `--binary` value must be the resolved path of the executable, `/usr/local/bin/opencode` in this image. OpenShell matches the path the kernel reports for the process that connects, not a symlink.

#### Step 7: Configure OpenCode and test

OpenCode runs as the `sandbox` user, whose home is `/sandbox`. Write the OpenCode provider config and initialize a git workspace with `openshell sandbox exec`, which runs as that user under the sandbox policy.

Replace `<vllm-service>`, `<vllm-namespace>`, `<vllm-port>` and `<model-name>` with your vLLM endpoint details. Use the same port as in Step 6:

```bash
openshell sandbox exec opencode -- bash -c '
mkdir -p ~/.config/opencode ~/workspace
cat > ~/.config/opencode/opencode.json << "CONF"
{
  "$schema": "https://opencode.ai/config.json",
  "provider": {
    "vllm": {
      "npm": "@ai-sdk/openai-compatible",
      "name": "vLLM",
      "options": {
        "baseURL": "http://<vllm-service>.<vllm-namespace>.svc.cluster.local:<vllm-port>/v1",
        "apiKey": "token"
      },
      "models": {
        "<model-name>": {
          "name": "<model-name>",
          "limit": {
            "context": 131072,
            "output": 16384
          }
        }
      }
    }
  },
  "model": "vllm/<model-name>",
  "small_model": "vllm/<model-name>",
  "enabled_providers": ["vllm"]
}
CONF
cd ~/workspace && git init -q
git config user.email "opencode@openshift.local"
git config user.name "OpenCode"
echo "Setup complete"
'
```

Adjust the `limit` values to match your model's context window. OpenCode defaults to 32000 output tokens, so models with a context of 32k or less silently hang; set `output` well below the model's context limit.

Test that OpenCode can reach the model:

```bash
openshell sandbox exec opencode --workdir /sandbox/workspace -- \
  opencode run "What is 2+2? Reply with just the number."
```

Expected output:

```text
> build · <model-name>

4
```

To start an interactive session:

```bash
openshell sandbox exec opencode --tty --workdir /sandbox/workspace -- opencode
```

#### Cleanup

```bash
# Delete the sandbox
openshell sandbox delete opencode

# Uninstall the OpenShell gateway
helm uninstall openshell -n <your-namespace>

# Delete build resources
oc delete buildconfig opencode-sandbox -n <your-namespace>
oc delete imagestream opencode-sandbox -n <your-namespace>

# Delete the namespace (removes everything)
oc delete project <your-namespace>
```

#### Troubleshooting

**Sandbox stuck in `Provisioning`:** Check the sandbox status for errors:

```bash
openshell sandbox get opencode -o json | jq .conditions
```

Common causes: image pull failure, a node kernel without Landlock (OpenShift 4.18 and earlier), or the Sandbox CRD controller not running.

**OpenCode errors with `not in a git directory`:** OpenCode requires a git repository in the working directory. Run `git init` in `/sandbox/workspace` and pass `--workdir /sandbox/workspace` (Step 7).

**Image pull errors:** The sandbox image must be in the cluster's internal registry. Build it via `oc start-build` (Step 4), not with local `podman build`.

**OpenCode hangs silently when connecting to vLLM or MLflow:** The sandbox's egress is policy-enforced. Verify you completed [Step 6](#step-6-allow-egress-to-your-model-endpoint), and look for `DENIED` lines in `openshell logs opencode`. Commands run with `oc exec` bypass the supervisor, so a raw `curl` there may succeed while OpenCode fails.

**OpenCode hangs with no output on models with <=32k context:** OpenCode defaults to requesting 32000 output tokens. If your model's context window is 32k or less, this overflows and causes a silent compaction loop. Set `limit.output` in the model config to a value well below the context window (see [Step 7](#step-7-configure-opencode-and-test)).

---

## Configuration (Kustomize Deployment)

The settings below apply to the kustomize-based deployment (web and CLI modes). For OpenShell sandbox configuration, see [Step 7](#step-7-configure-opencode-and-test) in the OpenShell section.

| Setting | Where to change | Notes |
|---------|----------------|-------|
| Model endpoint URL | `manifests/kustomization.yaml` (`BASE_URL`) | Cluster-internal DNS, e.g. `http://vllm-svc.vllm.svc.cluster.local/v1` |
| API key | `manifests/kustomization.yaml` (`API_KEY`) | Use `"token"` if auth is disabled |
| Model name | `manifests/kustomization.yaml` (`MODEL_NAME`) | Must match the model loaded in vLLM |
| Storage class | `manifests/kustomization.yaml` (patch section) | Default PVC is 10Gi |
| MCP servers | ConfigMap `opencode-web-mcp` | Optional; merged into config at startup |
| Provider (vLLM vs OGX) | `manifests/config-template.json` (`enabled_providers`) | Both enabled by default |

### Small Model

To use a lighter model for summarization, commit messages, and other quick tasks, set `SMALL_MODEL_NAME` in the deployment environment. If not set, it defaults to `MODEL_NAME`. Both models must be reachable through the configured provider endpoint.

### Session Persistence

OpenCode session history and workspace files persist across pod restarts. The container's working directory is set to the PVC mount (`/opt/app-root/workspace`), so files created during a session are stored on persistent storage. The entrypoint additionally redirects OpenCode's internal data directories to PVC-backed paths.

#### How It Works

| Default Path               | Redirected To                                       | Purpose                   |
|----------------------------|-----------------------------------------------------|---------------------------|
| `~/.config/opencode/`      | `/opt/app-root/workspace/.opencode/config/opencode/`| Configuration, settings   |
| `~/.local/share/opencode/` | `/opt/app-root/workspace/.opencode/data/opencode/`  | Session history, database |
| `~/.local/state/opencode/` | `/opt/app-root/workspace/.opencode/state/opencode/` | Locks, runtime state      |

The entrypoint creates symlinks from default XDG locations to PVC-backed paths and exports `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, and `XDG_STATE_HOME` to point at the persistent directories.

> **Note**: The container image creates `~/.local/state/` with 755 permissions, which prevents symlink creation under OpenShift's random UID (the root group cannot write to 755 directories). The entrypoint's `XDG_STATE_HOME` export works around this. If this is fixed upstream in the container image (by using 775 permissions), the workaround can be removed.

#### Customizing the Data Directory

Override the default location by setting the `OPENCODE_DATA_DIR` environment variable in the deployment:

```yaml
env:
  - name: OPENCODE_DATA_DIR
    value: /opt/app-root/workspace/my-custom-dir
```

The entrypoint creates `config/opencode/`, `data/opencode/`, and `state/opencode/` subdirectories within this path.

### Skills Injection

Skills extend OpenCode with custom instructions. No skills are included by default — you create and inject your own.

Skills are auto-discovered from `~/.config/opencode/skills/`. The skills ConfigMap is mounted at `/etc/opencode-skills/` and the entrypoint symlinks it into the config directory. Each skill must be in a subdirectory containing a `SKILL.md` file with YAML frontmatter.

#### Example: Creating a Code Review Skill

**1. Create a `SKILL.md` file:**

```markdown
---
name: code-review
description: Analyze code for correctness, security, and performance issues
---

# Code Review

When reviewing code, analyze for:

1. **Correctness** - Logic errors, edge cases, off-by-one errors
2. **Security** - Input validation, injection risks, hardcoded secrets
3. **Performance** - Unnecessary loops, N+1 queries, missing indexes
```

**2. Create a ConfigMap from your skill files:**

```bash
oc create configmap opencode-web-skills \
  --from-file=code-review-skill=./skills/code-review/SKILL.md
```

**3. Add an `items` mapping to the skills volume in your deployment manifest:**

The `items` mapping creates the subdirectory structure OpenCode expects:

```yaml
volumes:
  - name: skills
    configMap:
      name: opencode-web-skills
      optional: true
      items:
        - key: code-review-skill
          path: code-review/SKILL.md
```

**4. Restart the deployment:**

```bash
oc rollout restart deployment/opencode-web
```

### MCP Server Configuration

MCP (Model Context Protocol) servers extend OpenCode with additional tools. Inject MCP server configuration at startup via ConfigMap (`opencode-web-mcp`), extending the agent with additional tools without rebuilding the image.

The entrypoint merges the MCP config into the OpenCode configuration at startup:

```bash
# Create the ConfigMap
oc create configmap opencode-web-mcp \
  --from-file=mcp-servers.json=./mcp-servers.json

# Restart to pick up the config
oc rollout restart deployment/opencode-web
```

---

## MLflow Tracing

Enable MLflow tracing for OpenCode on Red Hat OpenShift AI.

For trace schema, backend comparisons, and latency benchmarks, see [deployment/docs/mlflow-tracing.md](deployment/docs/mlflow-tracing.md).

### Setup (Kustomize Deployment)

#### 1. Build the image

Use [`Containerfile.mlflow`](deployment/Containerfile.mlflow) instead of the base image. It extends the base OpenCode image with `mlflow[kubernetes]` and the pre-built `@mlflow/opencode` plugin.

```bash
cd agents/opencode/deployment
podman build --platform linux/amd64 -t opencode-mlflow:latest -f Containerfile.mlflow .
```

#### 2. Grant RBAC

Grant the `edit` role to the service account used by the deployment. Check your deployment's `serviceAccountName` — it may be `default` or a named account like `opencode-web`:

```bash
oc adm policy add-role-to-user edit -z <service-account-name> -n <your-namespace>
```

#### 3. Configure MLflow env vars

Find your MLflow tracking URI:

```bash
oc get svc -A | grep mlflow
# Use the service name, namespace, and port to construct:
# https://<service-name>.<namespace>.svc:<port>/mlflow
```

Set these env vars on the deployment:

| Env var | What to set |
|---|---|
| `MLFLOW_TRACKING_URI` | The URI from the command above |
| `MLFLOW_WORKSPACE` | Your namespace / project name |
| `MLFLOW_EXPERIMENT_NAME` | Name for your experiment (e.g., `opencode-traces`) |
| `MLFLOW_TRACKING_INSECURE_TLS` | `true` for dev/test, remove for production with proper TLS |
| `NODE_TLS_REJECT_UNAUTHORIZED` | `0` for dev/test, remove for production with proper TLS |
| `OPENCODE_MODE` | `web` (default) or `cli` for terminal mode |

#### 4. Deploy

**If deploying for the first time:** Add the env vars above and the MLflow entrypoint block from [`overlays/mlflow-tracing/entrypoint-patch.yaml`](deployment/overlays/mlflow-tracing/entrypoint-patch.yaml) to your deployment manifests before applying.

**If OpenCode is already deployed:** Make sure the deployment is using the MLflow image. Then apply the overlay:

```bash
cd agents/opencode/deployment
oc apply -k overlays/mlflow-tracing/
oc rollout restart deployment/<your-deployment-name>
```

### Verify Tracing

```bash
# Check startup logs
oc logs deployment/<your-deployment-name> | grep -i mlflow

# CLI mode
oc exec deployment/<your-deployment-name> -- bash -c '
  source $HOME/.mlflow-env 2>/dev/null
  cd /opt/app-root/workspace
  opencode run "What is 2+2?"
'

# Web mode: send a message in the browser, then check MLflow
```

### View Traces

```bash
oc get consolelink mlflow -o jsonpath='{.spec.href}'
```

Navigate to your workspace and experiment name to see traces.

### Key Notes

- The image must be built with [`Containerfile.mlflow`](deployment/Containerfile.mlflow)
- `MLFLOW_TRACKING_TOKEN` is read from the pod's SA token automatically
- The entrypoint handles plugin install, experiment creation, and auth — no manual plugin setup needed
- Until the next `@mlflow/opencode` npm release includes the workspace header fix, the entrypoint replaces the cached plugin with a build from the v3.14.0 release tag

> **TLS note:** `NODE_TLS_REJECT_UNAUTHORIZED=0` disables TLS verification for all Node.js connections in the container, not just MLflow. For production, use `NODE_EXTRA_CA_CERTS` instead. Upstream work is in progress to support `MLFLOW_TRACKING_INSECURE_TLS` and `MLFLOW_TRACKING_SERVER_CERT_PATH` scoped to MLflow connections only ([mlflow#24140](https://github.com/mlflow/mlflow/issues/24140)). Kubernetes-native auth (`MLFLOW_TRACKING_AUTH`) is also being added to the TypeScript SDK ([mlflow#24141](https://github.com/mlflow/mlflow/issues/24141)).

### OpenShell + MLflow Tracing

OpenCode 2 exports its own traces over OpenTelemetry (OTLP), and MLflow 3 accepts OTLP traces at `<tracking-uri>/v1/traces`. So tracing an OpenShell sandbox needs no plugin and no extra image: use the sandbox from [OpenShell Sandbox](#openshell-sandbox) and point OpenCode's exporter at MLflow. The `@mlflow/opencode` npm plugin is an OpenCode 1 plugin and does not load in OpenCode 2.

> Tested on: OpenShell 0.1.11, OpenShift 4.22, OpenCode 2.4.3 from the Red Hat AI agentic harness image, RHOAI MLflow (December 2026). With the provider (attached to a running sandbox), service account and Role below, `opencode run --standalone` exported traces to the MLflow route through the path-bound `/usr/local/bin/opencode` rule (`ALLOWED POST <mlflow-url>/v1/traces` and `DENIED POST <mlflow-url>/v1/logs` in `openshell logs`), and 38 traces appeared in the experiment. The supervisor swapped the provider placeholder for the token. With `stable_placeholder: true`, a `provider update` with a new token reached `ready` and left the sandbox's environment unchanged.

The trace exporter runs inside the OpenCode process, so the sandbox reaches MLflow only through a rule for `/usr/local/bin/opencode`. The MLflow token reaches the sandbox only as an OpenShell provider placeholder, which the supervisor swaps for the real token in the `Authorization` header.

Use MLflow's external URL (the `mlflow` console link, which goes through the cluster ingress), not the in-cluster `mlflow.<rhoai-namespace>.svc` address. OpenShell terminates TLS for inspected endpoints and checks the upstream certificate, and in OpenShell 0.1.11 it does not trust the OpenShift service CA that signs the in-cluster address, so those connections fail with `NET:FAIL` in `openshell logs`.

#### 1. Find the MLflow URL

```bash
MLFLOW_URL=$(oc get consolelink mlflow -o jsonpath='{.spec.href}')
MLFLOW_HOST=$(echo "$MLFLOW_URL" | sed -E 's#https://([^/]+).*#\1#')
echo "$MLFLOW_URL"
```

The URL ends in `/mlflow`. MLflow names its workspace after your namespace.

#### 2. Create a service account for tracing

Give the sandbox's MLflow identity only the access tracing needs: read and update experiments in your namespace.

```bash
oc create serviceaccount opencode-mlflow -n <your-namespace>

cat <<'EOF' | oc apply -n <your-namespace> -f -
apiVersion: rbac.authorization.k8s.io/v1
kind: Role
metadata:
  name: opencode-mlflow
rules:
  - apiGroups: ["mlflow.kubeflow.org"]
    resources: ["experiments"]
    verbs: ["get", "list", "update"]
EOF

oc create rolebinding opencode-mlflow -n <your-namespace> \
  --role=opencode-mlflow --serviceaccount=<your-namespace>:opencode-mlflow
```

#### 3. Create the experiment

Create the experiment once with your own login, and note the `experiment_id` in the output:

The token goes to `curl` on standard input, so it does not appear in the process list:

```bash
oc whoami -t | sed 's/^/Authorization: Bearer /' | \
  curl -s -X POST "$MLFLOW_URL/api/2.0/mlflow/experiments/create" \
  -H @- \
  -H "X-MLFLOW-WORKSPACE: <your-namespace>" \
  -H "Content-Type: application/json" \
  -d '{"name": "opencode-openshell-traces"}'
```

#### 4. Add an OpenShell provider for MLflow

A provider profile declares the MLflow endpoint, the binary allowed to call it, and where the credential goes. The endpoint and its single rule cover only `POST /mlflow/v1/traces`, so the token cannot be used for any other path on the MLflow host, which can be shared with other services. OpenCode also sends logs to `/mlflow/v1/logs`; MLflow does not store them, and the rule denies them.

```bash
cat > opencode-mlflow-profile.yaml <<EOF
id: opencode-mlflow
display_name: OpenCode MLflow tracing
description: MLflow tracking server for the OpenCode sandbox
category: other
credentials:
  - name: tracking_token
    description: Service account token for MLflow
    env_vars:
      - MLFLOW_TRACKING_TOKEN
    required: true
    stable_placeholder: true
    auth_style: bearer
    header_name: authorization
endpoints:
  - host: ${MLFLOW_HOST}
    port: 443
    path: /mlflow/v1/traces
    protocol: rest
    enforcement: enforce
    rules:
      - allow:
          method: POST
          path: /mlflow/v1/traces
binaries:
  - /usr/local/bin/opencode
EOF

openshell profile lint -f opencode-mlflow-profile.yaml
openshell profile import -f opencode-mlflow-profile.yaml
```

Create the provider from a token for the service account. `--credential MLFLOW_TRACKING_TOKEN` reads the value from your environment, so it never appears on the command line:

```bash
MLFLOW_TRACKING_TOKEN=$(oc create token opencode-mlflow -n <your-namespace> --duration=8h) \
  openshell provider create --name opencode-mlflow --type opencode-mlflow \
  --credential MLFLOW_TRACKING_TOKEN
```

#### 5. Attach the provider to the sandbox

Attach the provider to the `opencode` sandbox from [Step 5](#step-5-create-a-sandbox). The sandbox keeps running and keeps its workspace; processes started after the attach get the credential and the rule:

```bash
openshell sandbox provider attach opencode opencode-mlflow --wait
```

`openshell policy get opencode --full` now lists a `_provider_opencode_mlflow` rule for `/usr/local/bin/opencode` to your MLflow host on port 443, limited to `POST /mlflow/v1/traces`.

#### 6. Run OpenCode with tracing

Inside the sandbox, `MLFLOW_TRACKING_TOKEN` holds the provider's placeholder, not the token. Replace `<experiment-id>` with the ID from step 3:

```bash
openshell sandbox exec opencode --workdir /sandbox/workspace -- bash -c '
export OTEL_EXPORTER_OTLP_ENDPOINT="<mlflow-url>"
export OTEL_EXPORTER_OTLP_HEADERS="authorization=Bearer ${MLFLOW_TRACKING_TOKEN},x-mlflow-experiment-id=<experiment-id>,x-mlflow-workspace=<your-namespace>"
opencode run --standalone "What is 2+2? Reply with just the number."
'
```

`<mlflow-url>` is the value of `$MLFLOW_URL` from step 1. `--standalone` runs OpenCode's server in this process so it inherits the variables. For interactive sessions, OpenCode's background service is a separate process: set the same variables on it with `opencode service set env` (see OpenCode's troubleshooting documentation).

#### 7. View traces

Open `$MLFLOW_URL`, select your workspace (the namespace name), and open the experiment. Each OpenCode run appears as a trace.

**Token rotation:** The token from `oc create token` expires (8 hours above). Before it expires, create a new one and update the provider:

```bash
MLFLOW_TRACKING_TOKEN=$(oc create token opencode-mlflow -n <your-namespace> --duration=8h) \
  openshell provider update opencode-mlflow --credential MLFLOW_TRACKING_TOKEN

openshell sandbox provider status opencode opencode-mlflow
```

The profile sets `stable_placeholder: true`, so the placeholder in the sandbox stays the same across updates: a running OpenCode process, including the background service, sends the new token once `provider status` reports the update as installed. Without it, only processes started after the update would get the new token.

---

## A2A Discovery

OpenCode can be deployed as an A2A agent using the Agent-to-Agent (A2A) protocol, serving an agent card that enables service discovery.

**Current state:**

- Agent card server is implemented and running
- Agent card is accessible at `/.well-known/agent-card.json`
- Health checks are proxied
- A2A task execution is not yet implemented (tracked in RHAIENG-5826)

For full A2A deployment instructions, see [deployment/README-a2a.md](deployment/README-a2a.md).

---

## Security

### Kustomize Deployment

- **SCC**: Runs under `restricted-v2` — `runAsNonRoot`, drop all capabilities, seccomp RuntimeDefault. No special SCC grants required.
- **TLS**: Reencrypt termination end-to-end; serving certificate auto-generated by OpenShift.
- **RBAC**: OAuth proxy enforces Subject Access Review — users must have `get` on `services` in the deployment namespace.
- **Secrets**: Inline secrets in `kustomization.yaml` are for convenience only. For production, use Sealed Secrets, External Secrets Operator, or Secrets Store CSI Driver.

### OpenShell Sandbox

- **SCC**: OpenShell 0.1 needs no `privileged` SCC. The driver runs the sandbox with a non-root UID and GID from the namespace's range, and the OpenCode process runs as the `sandbox` user.
- **Auth**: The OpenShell gateway handles sandbox authentication via mTLS. No OAuth proxy is used.
- **Secrets**: Model endpoint credentials are passed via the OpenCode config file written in [Step 7](#step-7-configure-opencode-and-test). For production, consider mounting credentials from a Kubernetes Secret.

---

## Architecture

The web mode deployment runs a two-container pod:

1. **oauth-proxy** — OpenShift OAuth proxy sidecar handling authentication via TLS on port 8443
2. **opencode-web** — OpenCode application serving the web UI on port 8003

The entrypoint script (`manifests/entrypoint.sh`) handles:

- Persistence — working directory is `/opt/app-root/workspace` (PVC mount), so workspace files survive pod restarts
- Session data redirection — symlinks OpenCode's config, data, and state directories from default XDG locations to PVC-backed paths under `.opencode/`
- Git workspace initialization
- Config template variable substitution (BASE_URL, API_KEY, MODEL_NAME)
- Skills injection — symlinks ConfigMap-mounted skills into the config directory
- Optional MCP server config injection from a ConfigMap
- Mode switching between web and CLI

### Comparison: OpenShell Sandbox vs Kustomize Deployment

| | OpenShell sandbox | Kustomize deployment |
|--|-------------------|---------------------|
| **Image** | Red Hat AI agentic OpenCode harness image (`quay.io/aipcc/base-images/agentic/opencode`) | `odh-opencode-rhel9` (Go binary) |
| **Runtime** | Inside OpenShell gateway | Standalone pod on OpenShift |
| **Auth** | OpenShell gateway | OpenShift OAuth proxy |
| **Use case** | Sandboxed experimentation | Production RHOAI deployment |
| **Manifests** | Helm chart (OpenShell manages lifecycle) | `manifests/` in this directory |

---

## Image Reference

### Kustomize Base Image

| Field | Value |
|-------|-------|
| Image | `quay.io/opendatahub/odh-opencode-rhel9:20260619-194847e` |
| OpenCode version | Built from [opendatahub-io/opencode](https://github.com/opendatahub-io/opencode) |
| Base | UBI 9 minimal |
| License | MIT (OpenCode), Apache 2.0 (deployment manifests) |

| Layer | Purpose |
|-------|---------|
| UBI 9 minimal | RHEL-compatible base |
| OpenCode | Go binary built from source |
| git, jq, make, vim-minimal, diffutils, findutils, openssh-clients, patch, procps-ng, tar, gzip, which | CLI tools for development workflows |
| Python 3 + [uv](https://github.com/astral-sh/uv) | Python environment and package manager |

### OpenShell Sandbox Image

| Field | Value |
|-------|-------|
| Image | `quay.io/aipcc/base-images/agentic/opencode:2.4.3-1797260052`, pinned by digest in `Containerfile.openshell` |
| OpenCode version | 2.4.3 (from the harness image) |
| Policy | [`deployment/policy.yaml`](deployment/policy.yaml), copied to `/etc/openshell/policy.yaml` |
| MLflow tracing | Same image; OpenCode exports traces over OTLP (see [OpenShell + MLflow Tracing](#openshell--mlflow-tracing)) |

### Version Pinning

- **OpenCode**: the OpenShell sandbox image takes OpenCode from the harness image; to upgrade, pick a newer tag from `quay.io/aipcc/base-images/agentic/opencode` and pin its digest in `Containerfile.openshell`. Upgrades require a new image build and manifest update.
- **Base image**: pin to a specific tag for reproducible builds. Avoid `:latest` in production.
- **Image tag in manifests**: pin to a specific tag or digest in production.

---

## Project Structure

```text
agents/opencode/
├── README.md                         # This file — unified deployment guide
├── templates/opencode_agent/
│   ├── agent.yaml                    # Agent metadata for catalog
│   └── README.md                     # Catalog README
└── deployment/
    ├── README.md                     # File index
    ├── manifests/                    # Base kustomize manifests (web mode + OAuth)
    │   ├── kustomization.yaml        # Kustomize entrypoint
    │   ├── namespace.yaml
    │   ├── serviceaccount.yaml
    │   ├── deployment.yaml           # Two-container pod (oauth-proxy + opencode)
    │   ├── service.yaml
    │   ├── route.yaml
    │   ├── pvc.yaml
    │   ├── entrypoint.sh             # Container entrypoint (config, MCP, mode switching)
    │   └── config-template.json      # OpenCode provider config (vLLM + OGX)
    ├── overlays/
    │   ├── cli/                      # CLI mode overlay
    │   ├── example/                  # Template for custom environments
    │   └── mlflow-tracing/           # MLflow tracing overlay
    ├── Containerfile.openshell       # OpenShell sandbox variant
    ├── policy.yaml                   # Default OpenShell sandbox policy
    ├── Containerfile.mlflow          # MLflow tracing image variant
    ├── Containerfile.a2a             # A2A agent card discovery variant
    ├── entrypoint-a2a.sh             # Entrypoint for A2A variant
    ├── opencode-a2a-template.yaml    # OpenShift Template for A2A deployment
    ├── README-a2a.md                 # A2A deployment guide
    └── docs/                         # MLflow tracing schema and benchmarks
```

---

## Related Resources

- [deployment/README-a2a.md](deployment/README-a2a.md) — A2A agent discovery deployment
- [deployment/docs/mlflow-tracing.md](deployment/docs/mlflow-tracing.md) — tracing schema, backend comparisons, latency benchmarks
- [opendatahub-io/opencode](https://github.com/opendatahub-io/opencode) — container image source and CI
- [OpenCode upstream](https://github.com/anomalyco/opencode) — upstream project
