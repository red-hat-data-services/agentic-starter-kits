# Using Agentic Starter Kits with the RHOAI MaaS Gateway

Connect agentic-starter-kits agents to models served on a RHOAI 3.6 cluster
through the MaaS gateway (Praxis) — the sole public entrypoint for inference
APIs in RHOAI 3.6.

> **Migrating from OGX:** this guide replaces the former OGX showroom
> quickstart. RHOAI 3.6 removed OGX's public endpoints (OGX is now an
> internal-only backend); the flow below uses the MaaS gateway's API keys
> instead of Keycloak tokens, and the gateway's `/v1` endpoints instead of the
> OGX server. If you previously used
> `BASE_URL=https://<ogx-route>/v1` with a Keycloak JWT, switch to the
> coordinates in step 1 — everything else in the kits' workflow is unchanged.

## Prerequisites

- RHOAI 3.6+ cluster with the AI Gateway / MaaS component enabled and at least
  one model deployed (see [llm-d-deployment.md](llm-d-deployment.md); for
  full MaaS enablement — RHCL, Kuadrant, PostgreSQL — see the
  [MaaS guide](https://rh-aiservices-bu.github.io/rhoai-maas-guide/))
- `oc` CLI logged in to the cluster
- [uv](https://docs.astral.sh/uv/) installed
- This repo cloned locally

## 1. Get MaaS Gateway Coordinates

Find the gateway host and create an API key:

```bash
GATEWAY_HOST=$(oc get route maas-default-gateway -n openshift-ingress \
  -o jsonpath='{.spec.host}')

API_KEY=$(curl -sk -X POST \
  -H "Authorization: Bearer $(oc whoami -t)" \
  -H 'Content-Type: application/json' \
  -d '{"name":"starter-kits","expiresIn":"24h","subscription":"<SUBSCRIPTION>"}' \
  "https://${GATEWAY_HOST}/maas-api/v1/api-keys" | jq -r .key)
```

`<SUBSCRIPTION>` names a `MaaSSubscription` that caps the key's token budget —
ask your cluster operator which to use.

> **Note for CI / batch workloads:** the subscription's `tokenRateLimits` must
> be set high enough for the workload. The default budgets are small — a
> 10,000 tokens/minute cap is exhausted within seconds by the behavioral test
> suite (a single tool-calling exchange costs ~1–2k tokens), after which every
> request returns HTTP 429. The limit lives under
> `spec.modelRefs[*].tokenRateLimits` on the `MaaSSubscription` (per model ref,
> not at the spec top level).
>
> **Note:** If your cluster uses self-signed certificates, you may need to add `-k` to the curl commands. Avoid `-k` in production -- configure curl to trust your cluster's CA instead.

Verify connectivity by listing available models:

```bash
curl -s "https://${GATEWAY_HOST}/v1/models" \
  -H "Authorization: Bearer $API_KEY" | jq '.data[].id'
```

You should see at least one inference model in canonical publisher form
(e.g. `publishers/redhat-ods-applications/models/qwen/Qwen2.5-0.5B-Instruct`).
Note the model ID -- you'll need it below.

## 2. ReAct Agent (Smoke Test)

A simple ReAct agent with a dummy tool. Use this to confirm your gateway
connection works.

### 2.1 Set Up

```bash
cd agents/langgraph/templates/react_agent
make init
make env
```

### 2.2 Configure

Edit `.env` with your gateway details:

```ini
API_KEY=<paste $API_KEY value here>
BASE_URL=https://<your GATEWAY_HOST>/v1
MODEL_ID=publishers/redhat-ods-applications/models/qwen/Qwen2.5-0.5B-Instruct
```

> **Note:** Replace the model ID with whatever inference model your cluster serves. Run the `/v1/models` query from step 1 to check.

### 2.3 Run

```bash
make run-cli
```

This starts an interactive chat. Type a question and confirm you get a response from the model. Type `quit` to exit.

To run as a FastAPI server instead:

```bash
make run-app
```

This starts on `http://localhost:8000` with `POST /chat/completions` and `GET /health`.

## 3. Agentic RAG

The agentic-rag kit additionally needs an **embeddings model** behind the
gateway and a **vector store**. Since its migration off OGX vector_io
(RHAI-57246), retrieval is decoupled from the inference endpoint:

- **LLM and embeddings** both come from the gateway — set `BASE_URL`,
  `MODEL_ID`, and `EMBEDDING_MODEL` (an embeddings model ID from
  `GET /v1/models`) with the same `API_KEY`.
- **Vectors** live in a standalone backend selected by `VECTOR_STORE_PROVIDER`:
  `milvus` (Milvus Lite database file, the local default) or `pgvector`
  (a PostgreSQL database with the [pgvector](https://github.com/pgvector/pgvector)
  extension, used for OpenShift deployments — set the `POSTGRES_*` variables).

The deployed agent seeds its knowledge file into the vector store on startup
when the collection is empty (`AUTO_SEED=true`). See the kit's README for the
full configuration reference.

## API Key Expiry

MaaS API keys expire after the `expiresIn` you chose at creation (24h in the
example above). To refresh, re-run the key-creation command from step 1 and
update the `API_KEY` value in your `.env` file.

### CI key rotation (maintainers)

The GitHub workflows authenticate to the MaaS gateway with a repo-level key
(`API_KEY` variable + `OPENAI_API_KEY` secret, consumed by `eval-gating.yml`).
MaaS keys have a maximum lifetime of 30 days, and maas-api exposes no
key-list or key-delete endpoints — expired keys cannot be found or cleaned
up, only replaced. Rotation is therefore manual and needs a reminder:

```bash
# 1. Mint a fresh 30-day key on the CI cluster
GATEWAY_HOST=$(oc get route maas-default-gateway -n openshift-ingress \
  -o jsonpath='{.spec.host}')
curl -s -X POST \
  -H "Authorization: Bearer $(oc whoami -t)" \
  -H 'Content-Type: application/json' \
  -d '{"name":"ci-qg7","expiresIn":"720h","subscription":"<CI_SUBSCRIPTION>"}' \
  "https://${GATEWAY_HOST}/maas-api/v1/api-keys" | jq -r .key

# 2. Update the repo (from an agentic-starter-kits checkout)
gh variable set API_KEY --body "<new key>"
gh secret  set OPENAI_API_KEY --body "<new key>"
```

If this step is skipped, CI fails closed: every gateway request starts
returning 401 with no other symptom. Set a calendar reminder ~1 week before
the current key's `expiresAt`. (If the key-creation call returns a transient
404, retry it.)
