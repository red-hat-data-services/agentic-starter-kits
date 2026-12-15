# MaaS Gateway for Claude Code

Connect Claude Code to models served on RHOAI 3.6+ through the MaaS gateway (Praxis). The gateway is the cluster's sole public inference entrypoint, and it routes the Anthropic Messages API (`/v1/messages`) natively: vLLM (0.13.0+ / current RHOAI images) serves `/v1/messages` end-to-end, so no translation layer sits between Claude Code and the model.

## Architecture

```text
Claude Code  ──HTTPS──▶  MaaS gateway (maas-default-gateway)  ──▶  llm-d / vLLM
                         /v1/messages (native, end-to-end)
```

The gateway also serves `/v1/chat/completions`, `/v1/responses`, and `/v1/models`. Authentication uses MaaS API keys (`sk-oai-...`).

## Prerequisites

- A RHOAI 3.6+ cluster with the MaaS gateway deployed
- The model must have a context window >= 32K tokens (Claude Code's system prompt is ~23K tokens). For realistic coding work, 128K+ tokens is strongly recommended since CLAUDE.md, skills, file listings, and conversation easily push input past 100K tokens
- `oc` CLI logged into the target OpenShift cluster

## Setup

### 1. Get the gateway host

```bash
oc get route maas-default-gateway -n openshift-ingress -o jsonpath='{.spec.host}'
```

### 2. Create a MaaS API key

```bash
GATEWAY_HOST=$(oc get route maas-default-gateway -n openshift-ingress -o jsonpath='{.spec.host}')

curl -s -X POST "https://${GATEWAY_HOST}/maas-api/v1/api-keys" \
  -H "Authorization: Bearer $(oc whoami -t)" \
  -H "Content-Type: application/json" \
  -d '{"name": "claude-code"}'
```

The response contains the generated API key (`sk-oai-...`). Treat it like any other credential — store it in a Kubernetes Secret, not in committed YAML.

### 3. Configure Claude Code

```bash
oc set env deployment/claude-code \
  ANTHROPIC_BASE_URL=https://<gateway-host> \
  ANTHROPIC_AUTH_TOKEN=<sk-oai-... key> \
  CLAUDE_MODEL=publishers/<publisher>/models/<model>
```

- `ANTHROPIC_BASE_URL`: the gateway origin without `/v1`, for example `https://maas-default-gateway-openshift-ingress.apps.<cluster-domain>`. The Anthropic client appends `/v1/messages`
- `ANTHROPIC_AUTH_TOKEN`: the MaaS API key. Using `ANTHROPIC_AUTH_TOKEN` (instead of `ANTHROPIC_API_KEY`) skips the interactive wizard's key confirmation page
- `CLAUDE_MODEL`: the canonical model ID in `publishers/<publisher>/models/<model>` form — use the exact `id` value returned by `GET /v1/models`, for example `publishers/redhat-ods-applications/models/qwen/Qwen2.5-0.5B-Instruct`

For a full deployment manifest, see [`../deployment/deployment-maas-vllm.yaml`](../deployment/deployment-maas-vllm.yaml) (Option D in the [Claude Code deployment guide](../README.md)).

## Verifying the Messages API

```bash
GATEWAY_HOST=$(oc get route maas-default-gateway -n openshift-ingress -o jsonpath='{.spec.host}')

# Model listing
curl -s "https://${GATEWAY_HOST}/v1/models" \
  -H "Authorization: Bearer sk-oai-YOUR_API_KEY"

# Non-streaming request
curl -s -X POST "https://${GATEWAY_HOST}/v1/messages" \
  -H "Authorization: Bearer sk-oai-YOUR_API_KEY" \
  -H "Content-Type: application/json" \
  -H "anthropic-version: 2023-06-01" \
  -d '{"model":"publishers/<publisher>/models/<model>","max_tokens":50,"messages":[{"role":"user","content":"Hello"}]}'

# Streaming (SSE)
curl -s -X POST "https://${GATEWAY_HOST}/v1/messages" \
  -H "Authorization: Bearer sk-oai-YOUR_API_KEY" \
  -H "Content-Type: application/json" \
  -H "anthropic-version: 2023-06-01" \
  -d '{"model":"publishers/<publisher>/models/<model>","max_tokens":50,"stream":true,"messages":[{"role":"user","content":"Hello"}]}'
```

A successful non-streaming call returns an Anthropic Messages response (`content` blocks, `stop_reason`). The streaming response includes the SSE event types Claude Code expects: `message_start`, `content_block_start`, `content_block_delta`, `content_block_stop`, `message_delta`, `message_stop`.

## Migrating from the OGX Gateway

The former `agents/claude-code/ogx/` translation layer is obsolete in RHOAI 3.6. OGX's public endpoints were removed (OGX is internal-only now), and the MaaS gateway (`maas-default-gateway`, Route in `openshift-ingress`) is the sole public entrypoint. Because vLLM serves `/v1/messages` natively and the gateway routes it, Claude Code can point `ANTHROPIC_BASE_URL` straight at the gateway — there is nothing left to translate.

What changed:

- **Passthrough is the only mode.** The OGX translation/passthrough provider distinction (`remote::openai` vs `remote::vllm`) no longer exists. The `MAX_THINKING_TOKENS=0` workaround that OGX's translation mode required is gone; extended thinking now depends only on whether the backing model supports it.
- **Model IDs changed.** OGX exposed auto-discovered models with a `vllm/` prefix (e.g., `vllm/gpt-oss-120b`). The MaaS gateway uses canonical `publishers/<publisher>/models/<model>` IDs — use the exact value from `GET /v1/models`.
- **Auth changed.** Unauthenticated `fake` tokens are replaced by MaaS API keys (`sk-oai-...`) created via the gateway's key API.

If you previously deployed the standalone OGX manifests, delete them (`oc delete deployment ogx`, `oc delete service ogx-service`, `oc delete configmap ogx-config`, `oc delete networkpolicy allow-ogx-ingress`) and redeploy Claude Code with the gateway configuration above.

## Alternative: vLLM Direct

Claude Code can also point `ANTHROPIC_BASE_URL` directly at a vLLM service that serves `/v1/messages` natively, bypassing the gateway entirely. See [`../vllm/`](../vllm/) for a standalone vLLM deployment.
