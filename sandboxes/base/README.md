# OpenShell Base Image

Shared base image for agent sandbox flavors (today, Claude Code). Contains system dependencies, user configuration, and the OpenShell entrypoint — no language runtimes or agents.

## What's included

- **Base OS**: UBI 10 minimal (`registry.access.redhat.com/ubi10/ubi-minimal:10.1`)
- **System packages**: ca-certificates, curl, git, jq, iproute, nftables, bind-utils, procps-ng, vim-minimal, tar, gzip, ripgrep
- **Users**: `sandbox` (interactive, GID=0 for OpenShift arbitrary-UID) and `supervisor` (non-login). The GID 0 design covers the plain OpenShift arbitrary-UID case. Under OpenShell on OpenShift the driver assigns UID and GID from the namespace's uid-range annotation, so it does not apply to the OpenShell sandbox path.
- **Directories**: `/sandbox` (home), `/workspace` (working dir), `/etc/openshell/agents/` (install scripts)
- **Policy**: default `policy.yaml` at `/etc/openshell/policy.yaml`, written in the OpenShell policy schema (`version: 1`). OpenShell 0.1 and later refuse to start a sandbox whose image policy does not parse, so rebuild the base and flavor images after changing it.
- **Entrypoint**: smart entrypoint that accepts an agent name, installs it if missing, and execs into it

## What's NOT included

No language runtimes (Node.js, Python), no agents, no package managers beyond the OS. These are added by the flavor images that build on top of this base.

## Build

```bash
podman build --platform linux/amd64 -t openshell-base:latest .
```

Target size: 150-200 MB (currently ~184 MB).

## How flavor images use this

A flavor extends this base with its runtime and agent CLI:

```dockerfile
FROM quay.io/hmoghani/openshell-base:latest

USER 0
RUN microdnf install -y --nodocs nodejs npm && microdnf clean all

USER 1001
RUN curl -fsSL https://claude.ai/install.sh | bash -s -- "2.1.123"
WORKDIR /workspace
ENV AGENT_NAME=claude
```

The Claude Code flavor builds on this base: `agents/claude-code/deployment/Containerfile.openshell`.

Other OpenShell sandboxes use other base images, so changes to this base, including its policy, do not reach them:

- OpenClaw (`agents/openclaw/deployment/Containerfile.openshell`) uses the digest-pinned Red Hat AI agentic OpenClaw harness image (`quay.io/aipcc/base-images/agentic/openclaw`), which bundles no policy.
- Codex (`agents/codex/deployment/Containerfile.openshell`) uses the digest-pinned Red Hat AI agentic Codex harness image (`quay.io/aipcc/base-images/agentic/codex`), which bundles no policy.
- OpenCode (`agents/opencode/deployment/Containerfile.openshell`) uses the digest-pinned Red Hat AI agentic OpenCode harness image (`quay.io/aipcc/base-images/agentic/opencode`) with its own `policy.yaml`.

## Registry

Currently published to `quay.io/hmoghani/openshell-base:latest` for development and testing. The production target is `quay.io/redhat-ai/openshell-base`.
