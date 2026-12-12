# OpenClaw on OpenShift

> Tested: 2026-10-08 on OpenShift 4.22 with OpenClaw 2026.9.8 and vLLM model serving

**⚠ Important:** The container image used by the Kustomize deployment in this starter kit
(`ghcr.io/openclaw/openclaw`) is built and published by the
[OpenClaw upstream community](https://github.com/openclaw/openclaw),
**not by Red Hat**. It has not been built, scanned, or validated
according to Red Hat standards. Use it at your own discretion.
A Red Hat supported image may be provided in a future release.
The [OpenShell sandbox](#running-in-an-openshell-sandbox) path uses the Red Hat AI agentic
OpenClaw harness image instead.

Deploy [OpenClaw](https://github.com/openclaw/openclaw) on Red Hat OpenShift with vLLM model serving. The base manifests need no cluster-admin. The MLflow tracing path and the OpenShell sandbox path need cluster-scoped permissions (a created ClusterRole for tracing, and a ClusterRole, ClusterRoleBinding, and the Agent Sandbox CRDs for OpenShell).

For the full deployment guide, see [docs/raw-deployment.md](docs/raw-deployment.md).

## Prerequisites

- OpenShift 4.17+ with namespace-scoped access (`oc login`)
- A model serving endpoint (vLLM, KServe, or external API)
- Block storage class (gp3-csi, managed-csi, thin-csi) — not NFS

## Quick Start

```bash
oc new-project my-openclaw

# Edit manifests/02-configmap.yaml with your model endpoint
# Edit manifests/01-secret.yaml with your gateway token

oc apply -k manifests/
```

## Architecture

```text
                     +-----------------------+
                     |   OpenShift Route     |
                     |   (TLS edge)          |
                     +-----------+-----------+
                                 |
                                 v
              +------------------+------------------+
              |            Service                   |
              |        (ClusterIP :18789)            |
              +------------------+------------------+
                                 |
                                 v
              +------------------+------------------+
              |              Pod                     |
              |  +--------------------------------+  |
              |  | init-config (seeds state)      |  |
              |  +--------------------------------+  |
              |  +--------------------------------+  |
              |  | gateway  port 18789            |  |
              |  | + Secret, ConfigMap mounts     |  |
              |  +--------------------------------+  |
              |  +--------------------------------+  |
              |  | otel-collector (optional,      |  |
              |  | mlflow-tracing overlay)        |  |
              |  +---------------+----------------+  |
              |                  |                   |
              |           +------+------+            |
              |           | PVC (5Gi)   |            |
              |           +-------------+            |
              +--------------------------------------+
                         |
                         | OpenAI-compatible API
                         v
              +---------------------------+
              |  vLLM / KServe / API      |
              +---------------------------+
```

## Files

| File | Description |
|------|-------------|
| `manifests/01-secret.yaml` | Gateway authentication token and `VLLM_API_KEY` |
| `manifests/02-configmap.yaml` | Model endpoint and gateway configuration |
| `manifests/03-pvc.yaml` | Persistent storage for gateway state |
| `manifests/04-deployment.yaml` | OpenClaw gateway deployment |
| `manifests/05-service.yaml` | ClusterIP service |
| `manifests/06-route.yaml` | TLS edge route |
| `manifests/kustomization.yaml` | Kustomize entrypoint |
| `overlays/example/` | Example overlay for environment-specific config |
| `overlays/mlflow-tracing/` | MLflow tracing via OTel collector sidecar |
| `Containerfile.openshell` | OpenShell sandbox image build |

## Customization

| What | Where |
|------|-------|
| Model endpoint URL | `manifests/02-configmap.yaml` directly, or `overlays/<env>/configmap-patch.yaml` |
| Storage class | `manifests/03-pvc.yaml` directly, or `overlays/<env>/kustomization.yaml` (patch) |
| Namespace | `overlays/<env>/kustomization.yaml` (`namespace:` field) |
| Gateway token and `VLLM_API_KEY` | `manifests/01-secret.yaml` |
| Resource limits | Patch `manifests/04-deployment.yaml` |

## Docs

| Document | Description |
|----------|-------------|
| [docs/raw-deployment.md](docs/raw-deployment.md) | Full deployment guide: configuration, validation, troubleshooting |
| [docs/mlflow-tracing.md](docs/mlflow-tracing.md) | MLflow tracing with OTel collector sidecar (see also [shared TLS/RBAC guide](../../../docs/mlflow-openshift-auth-and-tls.md)) |
| [docs/model-compatibility.md](docs/model-compatibility.md) | Model testing results for agentic tool-calling |
| [docs/troubleshooting.md](docs/troubleshooting.md) | Common issues and fixes |
| [docs/installer-deployment.md](docs/installer-deployment.md) | Alternative deployment via [claw-installer](https://github.com/sallyom/claw-installer) |

## Related Projects

- [OpenClaw](https://github.com/openclaw/openclaw) — Upstream project
- [claw-installer](https://github.com/sallyom/claw-installer) — Web-based deployment tool with OpenShift plugin
- [openclaw-on-openshift](https://github.com/aakankshaduggal/openclaw-on-openshift) — Source repo with full docs

---

## Running in an OpenShell Sandbox

To run OpenClaw inside an [OpenShell](https://github.com/NVIDIA/OpenShell) sandbox, use the `Containerfile.openshell`. It uses the Red Hat AI agentic OpenClaw harness image (`quay.io/aipcc/base-images/agentic/openclaw`), pinned by digest, which already contains Node.js and the OpenClaw CLI.

### Build and push the image

Since OpenShell 0.1, `openshell sandbox create --from` takes an image reference or a rootfs tar archive (`.tar`, `.tar.gz`, or `.tgz`). This recipe uses an image reference, and a gateway running on a cluster pulls that image from a registry. Build the image and push it to a registry your cluster can pull from:

```bash
podman build --platform linux/amd64 -t <registry>/<namespace>/openclaw-sandbox:latest -f Containerfile.openshell .
podman push <registry>/<namespace>/openclaw-sandbox:latest
```

### Create a sandbox

Start the OpenClaw gateway as the sandbox's main process:

```bash
openshell sandbox create --name openclaw --detach \
  --from <registry>/<namespace>/openclaw-sandbox:latest \
  -- openclaw gateway --bind loopback --auth none --port 18789 --allow-unconfigured
```

The `--allow-unconfigured` flag starts the gateway without a model provider. Configure it with `openshell sandbox exec openclaw -- openclaw config patch --stdin`; the config persists at `/sandbox/.openclaw/openclaw.json` on the sandbox volume. An API key for a self-hosted endpoint requires an imported provider profile, since a profile that only repoints a base URL is treated as endpointless.

Forward the gateway port to your machine, then open `http://localhost:18789`:

```bash
openshell forward start 18789 openclaw --background
```

### Allow access to the model endpoint

The sandbox policy denies all network egress by default. Allow the Node.js binary that runs OpenClaw to reach your model endpoint:

```bash
openshell policy update openclaw \
  --add-endpoint <model-host>:<port> \
  --binary /usr/bin/node-26 \
  --rule-name model_endpoint --wait
```

The `--binary` value must be the resolved path of the executable (`/usr/bin/node-26` in this image). OpenShell matches the path the kernel reports for the process, not a symlink.

### What `Containerfile.openshell` does

Uses the Red Hat AI agentic OpenClaw harness image as is. That image provides:

- Node.js 26 and OpenClaw (MIT), installed under `/usr`
- The `sandbox` user with home `/sandbox`, which OpenShell copies into the sandbox's workspace volume
- An `openclaw` command that gives OpenClaw a private temporary directory and sets `OPENCLAW_NO_AUTO_UPDATE=1`, `DO_NOT_TRACK=1`, `OPENCLAW_DISABLE_BONJOUR=1` and `OPENCLAW_OFFLINE=1` unless you set them

`Containerfile.openshell` adds a default sandbox policy, [`policy.yaml`](policy.yaml), as `/etc/openshell/policy.yaml`. OpenShell uses it when the gateway supplies no policy for the sandbox; a gateway-wide or saved policy overrides it. Check what applies with `openshell policy get openclaw --full`. It sets the same limits the shared base image did:

- Filesystem: `/usr`, `/lib`, `/proc`, `/etc`, `/app`, `/var/log` and `/dev/urandom` are read-only; `/sandbox`, `/workspace`, `/tmp`, `/var/tmp` and `/dev/null` are read-write
- Landlock: `best_effort`, so the filesystem limits apply where the kernel supports Landlock
- Network: no egress rules, so all egress is denied until you add one (see the `openshell policy update` step above)
- Process: never root. The policy sets `run_as_user` and `run_as_group` to `sandbox` for Docker and Podman; the Kubernetes driver runs the agent as `sandbox` (on OpenShift, with a UID and GID from the namespace's range); `Containerfile.openshell` also ends with `USER sandbox`

Add your own layers between its `FROM` and `USER sandbox` lines, keeping `USER sandbox` last. To move to a newer OpenClaw, pick a tag from `quay.io/aipcc/base-images/agentic/openclaw` and pin its digest.

### Notes

- On Kubernetes, OpenShell runs the supervisor in its own separate pod, and inside the workload `openshell-sandbox` overrides the image command (running as PID 1 applies only to the VM runtime). The command after `--` becomes the sandbox's main process. Without a command, the sandbox starts a shell, and you start the gateway by hand: `openclaw gateway --bind loopback --auth none --port 18789 --allow-unconfigured`
- On OpenShift, OpenShell runs the sandbox with a UID and GID from the namespace's range. The sandbox works in `/sandbox`.
- Remove sandboxes created with OpenShell 0.0.x before an upgrade to 0.1, then recreate them afterward.
- Build with `--platform linux/amd64` when targeting x86_64 clusters from Apple Silicon machines.
- Tested on OpenShell 0.1.11 (gateway and CLI), OpenShift 4.22 (December 2026), with OpenClaw 2026.12.1-beta.4 from the Red Hat AI agentic harness image.
