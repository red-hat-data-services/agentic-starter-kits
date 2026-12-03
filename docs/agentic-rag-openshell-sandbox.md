# Agentic RAG in openShell sandbox

Deploy the agentic_rag agent inside an openShell sandbox on OpenShift
with egress control, filesystem isolation, API key authentication, and
a public HTTPS URL — from zero to a queryable agent.

All commands run from `agents/langgraph/templates/agentic_rag/`.

> **Note (RHOAI 3.6):** OGX public endpoints were removed in RHOAI 3.6. This guide now uses the MaaS gateway
> (Praxis) for both the LLM and embeddings, and a Milvus Lite database file inside the sandbox for vectors —
> the same architecture as the kit's regular deployment flow. See [maas-quickstart.md](maas-quickstart.md)
> for the full MaaS workflow, including API-key creation.

## Prerequisites

- OpenShift cluster with admin access (`oc` logged in)
- `openshell` CLI installed - see [OpenShell installation](https://github.com/NVIDIA/OpenShell?tab=readme-ov-file#installation)
- `helm` v3 installed
- A RHOAI 3.6+ MaaS gateway serving a chat model and an embeddings model, with an API key (`sk-oai-…`) — see the note above
- **Red Hat build of Agent Sandbox** operator installed (namespace `agent-sandbox-system`)

---

## Step 1 — Configure `.env`

```bash
make init   # creates .env from .env.example
```

Edit `.env` and fill in:

| Variable | Example | Description |
|---|---|---|
| `API_KEY` | `sk-oai-...` | MaaS gateway API key |
| `BASE_URL` | `https://maas-default-gateway-openshift-ingress.<apps-domain>/v1` | MaaS gateway endpoint |
| `MODEL_ID` | `publishers/<ns>/models/Qwen/Qwen2.5-7B-Instruct` | LLM model (canonical ID from `GET /v1/models`) |
| `EMBEDDING_MODEL` | `publishers/<ns>/models/nomic-ai/nomic-embed-text-v1.5` | Embeddings model served by the same gateway |
| `VECTOR_STORE_PROVIDER` | `milvus` | Vector store backend — `milvus` keeps vectors in a Milvus Lite file inside the sandbox |

## Step 2 — Install openShell gateway and connect CLI

```bash
make setup-gateway
```

This single command auto-detects `APPS_DOMAIN` from the cluster and:

1. Installs the openShell gateway via Helm (with wildcard SAN for service URLs)
2. Waits for the gateway pod to be ready
3. Disables mTLS client cert requirement (patches `gateway.toml` ConfigMap)
4. Creates a passthrough Route for the gateway
5. Registers the gateway in the openShell CLI
6. Verifies the connection (should print `Connected`)

**Verify the gateway:**

```bash
> oc get pods -n openshell
# NAME          READY   STATUS    RESTARTS   AGE
# openshell-0   1/1     Running   0          2m
```

## Step 3 — Build the sandbox image

```bash
make build-openshell
```

Creates an OpenShift BuildConfig and builds the image using
`Containerfile.openshell` in-cluster. Takes ~2 minutes.

The final output shows:

```bash
# Image ready: image-registry.openshift-image-registry.svc:5000/example-namespace/openshell-agentic-rag:latest
# Next: make deploy-openshell
```

**Verify the build:**

```bash
> oc get builds | grep openshell-agentic-rag
# openshell-agentic-rag-1   Source   Docker   Complete   2m
```

## Step 4 — Deploy

```bash
make deploy-openshell
```

This runs five sub-targets in sequence (each can also be run
independently for debugging):

| Sub-target | What it does |
|---|---|
| `make create-sandbox` | Grants image-pull access, deletes any existing sandbox, creates a new one (120s timeout) |
| `make wait-sandbox` | Polls until the sandbox phase is `Ready` (max 150s) |
| `make setup-egress` | Resolves the python binary path inside the sandbox, adds egress policy for the gateway (LLM + embeddings) and K8s API |
| `make load-docs-sandbox` | Seeds the sample documents into the sandbox vector store (optional — the agent also auto-seeds on startup) |
| `make start-agent` | Creates `agent-client` SA, generates token (stored in `agent-client-token` Secret), starts uvicorn, exposes the service URL, creates an OpenShift Route |

At the end it prints the agent URL and a curl example.
Total time: ~3 minutes.

**Verify the sandbox:**

Check the route:

```bash
> oc get route -n openshell openshell-rag-agent

# NAME                  HOST/PORT                                           PATH   SERVICES    PORT   TERMINATION   WILDCARD
# openshell-rag-agent   default--rag-sandbox--agent.openshell.apps.rosa.example.com         openshell   8080   passthrough   None
```

## Step 5 — Test

```bash
AGENT_URL="https://default--rag-sandbox--agent.openshell.$(oc get ingresses.config cluster -o jsonpath='{.spec.domain}')"

# Get the auto-generated token from the Secret
TOKEN=$(oc get secret agent-client-token -o jsonpath='{.data.token}' | base64 -d)

# Health check — no auth required
curl -sk "$AGENT_URL/health" | jq .
# Output:
# {"status": "healthy", "agent_initialized": true}
```

```bash
# Without token — 401
curl -sk "$AGENT_URL/chat/completions" -X POST \
  -H "Content-Type: application/json" \
  -d '{"messages":[{"role":"user","content":"hello"}]}'
# Output (error):
# {"error": "Missing API key (use X-Api-Key or Authorization: Bearer header)"}
```

```bash
# With SA token — RAG query
curl -sk "$AGENT_URL/chat/completions" -X POST \
  -H "Content-Type: application/json" \
  -H "X-Api-Key: $TOKEN" \
  -d '{"messages":[{"role":"user","content":"What are appropriate chunk sizes during document preparation? Answer using no more than one sentence."}]}' \
  | jq '.choices[0].message'
```

**Expected output:**

```json
{
  "role": "assistant",
  "content": "<think>\nOkay, let's see. The user is asking about appropriate chunk sizes during document preparation. I need to find the answer in the provided documents.\n\nLooking at Document 1, under Best Practices for RAG Systems, point 1. Document Preparation mentions \"Use appropriate chunk sizes (typically 500-1000 tokens)\". That seems to directly answer the question. \n\nI should check other documents to make sure there's no conflicting information. Document 3 talks about text splitters for chunking documents, but doesn't specify the size. Document 5 is about embeddings and doesn't mention chunk sizes. So the answer is from Document 1. The answer should be a single sentence starting with \"based on provided documents\".\n</think>\n\nbased on provided documents, appropriate chunk sizes during document preparation are typically 500-1000 tokens."
}
```

The response includes the agent's `<think>` reasoning process followed by the final answer grounded in retrieved documents.

---

## API documentation (Swagger UI)

The agent exposes interactive API docs via FastAPI's built-in Swagger UI at `/docs`:

```text
https://default--rag-sandbox--agent.openshell.<APPS_DOMAIN>/docs
```

![Swagger UI](../images/swagger_sandbox.png)

The `/docs` and `/health` endpoints are unauthenticated — only
`/chat/completions` requires an API key.

---

## Step 6 — Interactive Playground (Optional)

For a better experience, use the web-based playground UI instead of curl:

```bash
make playground-sandbox
```

This starts a Flask web UI on <http://localhost:5002> that:

- Auto-fetches the agent URL from the OpenShift Route
- Auto-fetches the SA token from the `agent-client-token` Secret
- Provides a chat interface with streaming responses
- Maintains conversation history across messages
- Collapses reasoning steps and retrieved context into expandable sections

![Sandbox Playground](../images/sandbox_playground.png)

**Requirements:**

- `oc` CLI logged into OpenShift with access to `openshell` namespace
- Flask (already in dependencies)

To override auto-detection, set `AGENT_URL` and `AGENT_TOKEN` environment variables before running.

---

## How auth works

`auth_wrapper.py` wraps the agent's FastAPI app with an auth
middleware — **no agent source code is modified** (`main.py`, `src/`
are untouched).

- Only `/chat/completions` is protected; `/health` passes through
- **K8s SA token**: `make start-agent` creates a `agent-client`
  ServiceAccount, generates a token (7-day TTL), stores it in
  `agent-client-token` Secret. The agent validates tokens via the
  Kubernetes TokenReview API from inside the sandbox.
- Tokens are sent via `X-Api-Key` header.
- `Containerfile.openshell` uses `auth_wrapper:app` as the uvicorn entrypoint
- The openShell gateway is deployed with `allowUnauthenticatedUsers=true` —
  this is intentional. The gateway itself does not enforce authentication;
  instead, `auth_wrapper.py` inside the sandbox validates K8s SA tokens
  on a per-endpoint basis.
- The agent process runs in the background without a supervisor (`&`).
  If it crashes, re-run `make start-agent`. For production deployments,
  consider adding a process supervisor or relying on Kubernetes restart
  policies.

## Troubleshooting

**Agent returns `null` responses**: The vector store may be empty or the collection misconfigured. Run `make load-docs-sandbox` to seed it, then restart the agent with `make start-agent`.

**Backend returns 401 Unauthorized**: MaaS API key may have expired or been revoked. Generate a new key and update `API_KEY` in `.env` (see [maas-quickstart.md](maas-quickstart.md)).

**Embeddings requests fail**: `EMBEDDING_MODEL` must be an embeddings model registered behind the gateway (check `GET /v1/models`), and `EMBEDDING_DIMENSION` must match its output dimension.

## Cleanup

```bash
# Remove sandbox and route
make undeploy-openshell

# Remove gateway, helm release, secrets, build artifacts
make teardown-gateway && oc delete bc,is openshell-agentic-rag 2>/dev/null
```
