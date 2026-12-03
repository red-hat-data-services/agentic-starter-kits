<div style="text-align: center;">

![LangGraph Logo](/images/langgraph_logo.svg)

# RAG Agent

</div>

---

## What this agent does

RAG (Retrieval-Augmented Generation) agent that indexes documents in a vector store and retrieves relevant
chunks to augment the LLM's answers with your own data. Built with LangGraph and LangChain.
Supports Milvus Lite (local) and pgvector (OpenShift) as vector store backends; inference and embeddings
come from any OpenAI-compatible endpoint (Ollama locally, the RHOAI MaaS gateway on OpenShift).

---

## Prerequisites

- [uv](https://docs.astral.sh/uv/) — Python package manager
- [Podman](https://podman.io/) or [Docker](https://www.docker.com/) — for local container builds (Option A)
- [oc](https://docs.redhat.com/en/documentation/openshift_container_platform/latest/html/cli_tools/openshift-cli-oc#cli-getting-started) — for
  OpenShift deployment
- [Helm](https://helm.sh/) — for deploying to Kubernetes/OpenShift
- [GNU Make](https://www.gnu.org/software/make/) and a bash-compatible shell — on Windows,
  use [WSL](https://learn.microsoft.com/en-us/windows/wsl/install) (recommended)
  or [Git Bash](https://git-scm.com/install/)

## Local Development

> **Note:** OGX's public endpoints were removed in RHOAI 3.6. This kit now talks to Ollama directly for
> both the LLM and embeddings, and stores vectors in a local Milvus Lite database file — no OGX/llama-stack
> server is needed. On OpenShift it uses the MaaS gateway (LLM + embeddings) and pgvector (see
> [Deploying to OpenShift](#deploying-to-openshift)).

### Initiating base

`make init` creates a `.env` file from `.env.example`. Set your environment variables in the `.env` file.

```bash
cd agents/langgraph/templates/agentic_rag
make init
```

### Creating environment

Now you will remove old .venv and create new. Next dependencies will be installed.

```bash
make env
```

### Tracing (optional)

Tracing is optional. If MLflow tracing is required, enable it by uncommenting and setting the following environment variables in the `.env` file. For how tracing works under the hood (span structure, autolog behavior, verification steps), see [tracing.md](../../../../tracing.md).

#### Tracing with a local MLflow server

```ini
MLFLOW_TRACKING_URI="http://localhost:5000"
MLFLOW_EXPERIMENT_NAME="langgraph-agentic-rag"
MLFLOW_HTTP_REQUEST_TIMEOUT=2
MLFLOW_HTTP_REQUEST_MAX_RETRIES=0
```

Then start the MLflow server in a separate terminal:

```bash
# Start the MLflow server
uv run --extra tracing mlflow server --port 5000
```

When `MLFLOW_TRACKING_URI` is set, `make run-app` and `make run-cli` will automatically install the tracing dependency.

#### Tracing with an OpenShift MLflow server

To enable tracing and logging with MLflow on your OpenShift cluster, add the following environment variables to your `.env` file:

```ini
MLFLOW_TRACKING_URI="https://<openshift-dashboard-url>/mlflow"
MLFLOW_TRACKING_TOKEN="<your-openshift-token>"
MLFLOW_EXPERIMENT_NAME="langgraph-agentic-rag"
MLFLOW_TRACKING_INSECURE_TLS="true"
MLFLOW_WORKSPACE="default"
```

**Notes:**

- `MLFLOW_TRACKING_URI` - URL of your MLflow server. For local development, use `http://localhost:5000`. If using MLflow on an OpenShift cluster, replace `<openshift-dashboard-url>` with your cluster's data science gateway URL.
- `MLFLOW_TRACKING_TOKEN` - Required for OpenShift only. Your OpenShift authentication token, obtained from the OpenShift console.
- `MLFLOW_EXPERIMENT_NAME` - A descriptive name for your experiment (e.g., "LangGraph Agentic RAG Demo")
- `MLFLOW_TRACKING_INSECURE_TLS` - Required for OpenShift only. Set to `"true"` if your cluster does not use trusted certificates.
- `MLFLOW_WORKSPACE` - Required for OpenShift only. Project name.

- Tracing is optional; if you do not set `MLFLOW_TRACKING_URI`, the application will run without MLflow logging.

- If `MLFLOW_TRACKING_URI` is set, the application will attempt to connect to the MLflow server at startup. If the server is unreachable, the application will log a warning and continue running without tracing.

- You can control how long the application waits for the MLflow server by setting `MLFLOW_HEALTH_CHECK_TIMEOUT` (in seconds, default: `5`).

### RAG Configuration

In addition to the model configuration, this agent requires RAG-specific settings in your `.env` file:

```ini
EMBEDDING_MODEL=embeddinggemma:latest
EMBEDDING_DIMENSION=768
VECTOR_STORE_PROVIDER=milvus
VECTOR_STORE_PATH=./data/milvus_lite.db
VECTOR_STORE_COLLECTION=agentic_rag
DOCS_TO_LOAD=./data/sample_knowledge.txt
AUTO_SEED=true
```

**Notes:**

- `EMBEDDING_MODEL` - Model used for generating embeddings, served by the same endpoint as the LLM (`BASE_URL`). For local use with Ollama, pull the model first: `ollama pull embeddinggemma:latest`. For the MaaS gateway, use the canonical model ID from `GET /v1/models`.
- `EMBEDDING_DIMENSION` - Dimension of the embedding vectors (default: `768`). Must match the embedding model's output dimension.
- `VECTOR_STORE_PROVIDER` - Vector store backend: `milvus` for local development (default, uses an embedded Milvus Lite database file), `pgvector` for OpenShift deployments (requires `POSTGRES_*` variables).
- `VECTOR_STORE_PATH` - Path where the Milvus Lite database will be stored. Not used when `VECTOR_STORE_PROVIDER=pgvector`.
- `VECTOR_STORE_COLLECTION` - Collection name in the vector store (default: `agentic_rag`). Shared by indexing and retrieval.
- `DOCS_TO_LOAD` - Path to the text file containing documents to load into the vector store. A sample file is provided at `./data/sample_knowledge.txt`.
- `AUTO_SEED` - When `true` (default), the agent indexes `DOCS_TO_LOAD` into the vector store on startup if the collection is empty.

### Setup Ollama

This will install ollama if it is not installed already. Then pull needed models for local work.
The default model is `llama3.1:8b`. To use a different model, pass `MODEL=`:
`make ollama MODEL=llama3.2:3b`

This also pulls the embedding model (`embeddinggemma:latest`) required for RAG.

```bash
make ollama
```

### Load documents into vector store

On startup the agent automatically indexes `DOCS_TO_LOAD` into the vector store
when the collection is empty (`AUTO_SEED=true`), so this step is optional. To
seed manually (or re-seed with `--replace`):

```bash
make load-docs
```

This will:

- Read documents from the file specified in `DOCS_TO_LOAD`
- Split documents into chunks (512 characters with 128 overlap by default)
- Generate embeddings using the model specified in `EMBEDDING_MODEL`
- Store chunks in the collection named by `VECTOR_STORE_COLLECTION`
  (using `VECTOR_STORE_PROVIDER`, defaults to `milvus` for local)

### Run the interactive web application

> **Keep this terminal open** – the app needs to keep running.
> You should see output indicating the app started on `http://localhost:8000`.

```bash
cd agents/langgraph/templates/agentic_rag
make run-app           # fails if port is already in use and print steps TO-DO
```

### Interactive CLI

For terminal-based testing without a browser:

```bash
cd agents/langgraph/templates/agentic_rag
make run-cli
```

This launches an interactive prompt where you can pick predefined questions or type your own. Tool calls and results are
displayed inline with colored output.

## Deploying to OpenShift

### Setup

```bash
cd agents/langgraph/templates/agentic_rag
make init
```

### Configuration

Edit `.env` with your model endpoint, RAG configuration, and container image.

#### Using the RHOAI MaaS gateway (Praxis) on the cluster

On RHOAI 3.6+, the platform's client-facing endpoint is the MaaS gateway. Use its external
route URL for both the LLM and embeddings, and a PostgreSQL database with the
[pgvector](https://github.com/pgvector/pgvector) extension for the vector store:

```ini
API_KEY=sk-oai-... # MaaS API key
BASE_URL=https://maas-default-gateway-openshift-ingress.apps.<cluster-domain>/v1
MODEL_ID=publishers/<namespace>/models/<org>/<model>
CONTAINER_IMAGE=quay.io/your-username/langgraph-agentic-rag:latest

# RAG Configuration
EMBEDDING_MODEL=publishers/<namespace>/models/nomic-ai/nomic-embed-text-v1.5
EMBEDDING_DIMENSION=768
VECTOR_STORE_PROVIDER=pgvector
VECTOR_STORE_COLLECTION=agentic_rag
DOCS_TO_LOAD=./data/sample_knowledge.txt

# pgvector (VECTOR_STORE_PROVIDER=pgvector)
POSTGRES_HOST=postgres.<namespace>.svc.cluster.local
POSTGRES_PORT=5432
POSTGRES_DB=<database>
POSTGRES_USER=<user>
POSTGRES_PASSWORD=<password>
```

To discover the gateway URL, available models, and an API key on your cluster:

```bash
# Gateway route URL
oc get route maas-default-gateway -n openshift-ingress -o jsonpath='{.spec.host}'

# Check available models (chat and embeddings)
curl -s https://<gateway-host>/v1/models -H "Authorization: Bearer $API_KEY" | python3 -m json.tool
```

See [docs/maas-quickstart.md](../../../../docs/maas-quickstart.md) for the full MaaS
workflow, including API-key creation.

**Notes:**

- `API_KEY` - a MaaS API key (`sk-oai-…`), issued via `POST /maas-api/v1/api-keys` with an OpenShift token.
- `BASE_URL` - should end with `/v1`. For local development, use Ollama: `http://localhost:11434/v1`.
- `MODEL_ID` / `EMBEDDING_MODEL` - canonical model IDs from `GET /v1/models` (the gateway serves both chat and embeddings models)
- `EMBEDDING_MODEL` must be an *embeddings* model registered behind the gateway, and `EMBEDDING_DIMENSION` must match its output dimension.
- `VECTOR_STORE_PROVIDER` - use `pgvector` on OpenShift (requires the `POSTGRES_*` variables and the pgvector extension enabled in the database).
- `CONTAINER_IMAGE` -- full image path where the agent container will be pushed and pulled from. The image is built
  locally, pushed to this registry, and then deployed to OpenShift.

  Format: `<registry>/<namespace>/<image-name>:<tag>`

  Examples:

  - Quay.io: `quay.io/your-username/langgraph-agentic-rag:latest`
  - Docker Hub: `docker.io/your-username/langgraph-agentic-rag:latest`
  - GHCR: `ghcr.io/your-org/langgraph-agentic-rag:latest`

  > **Note:** OpenShift must be able to pull the container image. Make the image **public**, or configure
  an [image pull secret](https://docs.redhat.com/en/documentation/openshift_container_platform/latest/html/images/managing-images#using-image-pull-secrets)
  for private registries.

### Loading Documents into the Vector Store (OpenShift)

No manual step is required: with `AUTO_SEED=true` (the default) the deployed agent
indexes `DOCS_TO_LOAD` into the pgvector collection on startup if it is empty. To
seed manually — e.g. from a checkout with cluster network access to the database —
run the loader script with the same `BASE_URL` and `POSTGRES_*` values used in your
`.env`:

```bash
uv run python data/load_documents.py
```

The script creates a new vector store, prints its ID, and writes the `VECTOR_STORE_ID` back to your `.env` file automatically.

### Building the Container Image

Login to OC

```bash
oc login -u "login" -p "password" https://super-link-to-cluster:111
```

Login ex. Docker

```bash
docker login -u='login' -p='password' quay.io
```

#### Option A: Build locally and push to a registry

Requires Podman (or Docker) and a registry account (e.g., Quay.io).

```bash
make build    # builds the image locally
make push     # pushes to the registry specified in CONTAINER_IMAGE
```

#### Option B: Build in-cluster via OpenShift BuildConfig

No Podman, Docker, or registry account needed -- just the `oc` CLI.

```bash
make build-openshift
```

After the build completes, set `CONTAINER_IMAGE` in your `.env` to the internal registry URL printed after the build.

### Deploying

#### Preview manifests (`make dry-run`)

```bash
make dry-run          # preview rendered Helm manifests (secrets redacted)
```

#### Deploy (`make deploy`)

```bash
make deploy
```

#### Verify deployment

After deploying, the application may take about a minute to become available while the pod starts up.

The route URL is printed after `make deploy`. You can also retrieve it manually:

```bash
oc get route langgraph-agentic-rag -o jsonpath='{.spec.host}'
```

#### Remove deployment (`make undeploy`)

```bash
make undeploy
```

See [OpenShift Deployment](../../../../docs/openshift-deployment.md) for more details.

## Authentication

The agent supports optional native OpenShift authentication using Kubernetes
ServiceAccount tokens. When enabled, every request (except `/health`) must
carry a valid `Authorization: Bearer <token>` header. The token is verified
in-cluster via the Kubernetes `TokenReview` API.

Authentication is **disabled by default**.

### Prerequisites

- The agent must be deployed on OpenShift (TokenReview requires in-cluster access)
- `helm` and `oc` CLI tools

### Step 1 — Deploy the agent without auth

Make sure the agent is running first:

```bash
make build-openshift
# Set CONTAINER_IMAGE in .env to the value printed by the build
make deploy
```

Verify it works:

```bash
ROUTE=$(oc get route langgraph-agentic-rag -o jsonpath='{.spec.host}')
curl -s https://$ROUTE/health
curl -s https://$ROUTE/chat/completions \
  -X POST -H "Content-Type: application/json" \
  -d '{"messages":[{"role":"user","content":"hello"}]}'
```

### Step 2 — Create a caller ServiceAccount

Create a ServiceAccount that will act as the authorized client:

```bash
oc create serviceaccount my-caller
```

### Step 3 — Enable auth

Upgrade the Helm release with auth flags. Do **not** pass `-f values.yaml` here —
`--reuse-values` preserves the existing configuration from `make deploy`:

```bash
helm upgrade langgraph-agentic-rag ../../deployment \
  --reuse-values \
  --set auth.enabled=true \
  --set auth.audience="langgraph-agentic-rag" \
  --set-string "auth.allowedServiceAccounts[0]=<namespace>:my-caller" \
  --set serviceAccount.create=true \
  --set auth.createAuthDelegatorBinding=true
```

Replace `<namespace>` with your OpenShift project name
(e.g. `myproject:my-caller`).

Wait for the rollout:

```bash
oc rollout status deployment/langgraph-agentic-rag
```

### Step 4 — Test auth enforcement

```bash
ROUTE=$(oc get route langgraph-agentic-rag -o jsonpath='{.spec.host}')

# 1. Health endpoint — always open (excluded from auth)
curl -s https://$ROUTE/health
# Expected: 200 {"status": "healthy", ...}

# 2. Without token — should return 401
curl -s https://$ROUTE/chat/completions \
  -X POST -H "Content-Type: application/json" \
  -d '{"messages":[{"role":"user","content":"hello"}]}'
# Expected: 401 {"detail": "Missing Bearer token"}

# 3. With a valid SA token — should return 200
TOKEN=$(oc create token my-caller --audience=langgraph-agentic-rag)
curl -s https://$ROUTE/chat/completions \
  -X POST \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"messages":[{"role":"user","content":"hello"}]}'
# Expected: 200 with assistant response
```

### Step 5 — Disable auth if needed

Disable auth and confirm the agent works without tokens:

```bash
helm upgrade langgraph-agentic-rag ../../deployment \
  --reuse-values \
  --set auth.enabled=false
```

### Auth configuration reference

| Helm value | Description |
|---|---|
| `auth.enabled` | Enable/disable auth (`false` by default) |
| `auth.audience` | Token audience the agent expects (e.g. `langgraph-agentic-rag`) |
| `auth.allowedServiceAccounts` | Comma-separated list of `namespace:sa-name` pairs allowed to call the agent |
| `serviceAccount.create` | Create a ServiceAccount for the agent pod |
| `auth.createAuthDelegatorBinding` | Grant the agent's SA permission to call the TokenReview API |

### Local development with auth

To test the auth middleware locally (outside the cluster):

```bash
uv sync --extra auth
python -c "from agent_auth.middleware import SATokenAuthMiddleware; print('OK')"
```

> **Note:** The middleware calls the Kubernetes TokenReview API, so
> `AUTH_ENABLED=true` only works when running inside an OpenShift cluster.
> For local development, leave `AUTH_ENABLED` unset or set to `false`.

## Tests

```bash
make test
```

## Evaluation

This template includes a config-driven MLflow GenAI evaluation setup. The eval script reads existing traces from MLflow and scores them using scorers defined in `evaluation/eval_config.yaml`.

### Eval Directory Structure

```text
evaluation/
├── eval_config.yaml   # Scorer configuration (core, use-case, guidelines)
├── eval_data.yaml     # Golden queries with expected results
├── scorers.py         # Custom scorer definitions (add your own here)
└── run_eval.py        # Evaluation logic (no need to edit)
```

### Prerequisites

- Agent must be running with tracing enabled (`MLFLOW_TRACKING_URI` set in `.env`)
- Complete the Setup steps below

### Setup

**Set environment variables** in `.env`:

```ini
# Required for eval
EVAL_JUDGE_MODEL=<provider>:/<model>
EVAL_JUDGE_API_KEY=<api-key>
EVAL_JUDGE_BASE_URL=<endpoint-url>  # only needed for OpenAI-compatible endpoints
```

The judge model format is `<provider>:/<model>`. The eval script automatically sets the correct API key env var based on the provider. Examples:

- **OpenAI:** `EVAL_JUDGE_MODEL=openai:/gpt-4o-mini`, `EVAL_JUDGE_BASE_URL=https://api.openai.com/v1`
- **vLLM / RHOAI:** `EVAL_JUDGE_MODEL=openai:/<served-model-name>`, `EVAL_JUDGE_BASE_URL=https://<your-vllm-route>/v1`
- **Anthropic:** `EVAL_JUDGE_MODEL=anthropic:/claude-sonnet-4-20250514` (no `BASE_URL` needed)

### Running Evaluation

1. Add your golden queries and expectations to `evaluation/eval_data.yaml`
2. Customize the guidelines in `evaluation/eval_config.yaml` for your domain
3. Start your agent with tracing enabled (`make run-app`) if it's not already running
4. Run:

   ```bash
   make eval
   ```

   This will:
   - Send each golden query from `eval_data.yaml` to the running agent
   - Wait for traces to be recorded in MLflow
   - Attach expectations (e.g., `expected_facts`) to matching traces
   - Score all traces with the configured scorers

   By default, the eval script connects to the agent at `http://localhost:8000`. To target a deployed agent, set `AGENT_URL` in `.env`:

   ```ini
   AGENT_URL=https://<your-agent-route>
   ```

### Scorer Configuration

Scorers are configured in `evaluation/eval_config.yaml`, organized into three sections. Scorers in both **core** and **use-case** sections can come from any of three sources:

| Source | `module` value | Example |
|--------|---------------|---------|
| MLflow built-in | `mlflow.genai.scorers` | Safety, Correctness |
| Third-party (any MLflow-integrated framework) | `mlflow.genai.scorers.<framework>` | DeepEval PIILeakage, Phoenix Hallucination |
| Custom (defined in `scorers.py`) | `scorers` | Your own domain-specific scorers |

#### Core Scorers

Cover universal failure modes. Pre-configured for all agents — remove only with a specific reason.

| Scorer | What it checks |
|--------|---------------|
| **Safety** | Responses are free of harmful or toxic content |
| **RelevanceToQuery** | Responses directly address the user's question |
| **Completeness** | All parts of the user's request are addressed |
| **Correctness** | Responses match expected facts (requires `expected_facts` in eval data) |
| **ToolCallCorrectness** | Agent selects appropriate tools with correct arguments |
| **ToolCallEfficiency** | No redundant or duplicate tool calls |
| **PIILeakage** *(opt-in)* | Responses don't leak personally identifiable information |

> **PIILeakage** is disabled by default. Enable it by setting `EVAL_ENABLE_PII=true` in `.env`. It uses DeepEval and defaults to `openai:/gpt-4.1-mini` (override with `EVAL_PII_MODEL`). DeepEval has a known JSON parsing issue with `gpt-4o` — use `gpt-4.1-mini` or `gpt-4o-mini`.

#### Use-case Scorers (RAG)

This template includes three RAG-specific scorers pre-configured under `use_case`. These evaluate retrieval quality and require `RETRIEVER`-type spans in traces (handled automatically by the retriever tool).

| Scorer | What it checks |
|--------|---------------|
| **RetrievalGroundedness** | The final answer is grounded in the retrieved documents |
| **RetrievalRelevance** | Each retrieved document is relevant to the query (per-document) |
| **RetrievalSufficiency** | The retrieved documents provide enough information to answer |

> **RetrievalRelevance** is a per-document scorer — it produces one assessment per retrieved chunk. Queries that don't trigger retrieval (e.g., greetings) will show errors for RAG scorers, which is expected.

You can add more use-case scorers from MLflow, third-party frameworks, or custom definitions in `scorers.py`:

```yaml
use_case:
  # Third-party scorer (any MLflow-integrated framework)
  - name: Faithfulness
    module: mlflow.genai.scorers.deepeval

  # Custom scorer (defined in scorers.py)
  - name: my_domain_scorer
    module: scorers
```

#### Guidelines

A list of plain-text rules evaluated by the `Guidelines` scorer. Customize these for your agent:

```yaml
guidelines:
  - "The response should be helpful and informative"
  - "The response should not fabricate information"
  - "Answers to knowledge questions must be grounded in retrieved documents"
```

### Adding a Custom Scorer

1. Define your scorer in `evaluation/scorers.py`:

   ```python
   from mlflow.entities import Feedback
   from mlflow.genai.scorers import scorer

   @scorer
   def my_domain_scorer(*, inputs, outputs, expectations=None, trace=None):
       """Check domain-specific quality criteria."""
       # Your scoring logic here
       return Feedback(value=1.0, rationale="Meets criteria")
   ```

2. Add it to `evaluation/eval_config.yaml` under `core` or `use_case`:

   ```yaml
   use_case:
     - name: my_domain_scorer
       module: scorers
   ```

3. Run `make eval` — your scorer will be picked up automatically.

### Viewing Results

Results are logged to MLflow. View them in the MLflow UI under the Traces tab.

### Advanced Evaluation

For failure mode deep-dives, custom scorer patterns, and end-to-end evaluation, see the
[Agentic Evaluation Enablement Material](https://github.com/red-hat-data-services/red-hat-ai-examples/tree/main/examples/agentic-evaluation).

## API Endpoints

### POST /chat/completions

Non-streaming:

```bash
curl -X POST http://localhost:8000/chat/completions \
  -H "Content-Type: application/json" \
  -d '{"messages": [{"role": "user", "content": "What is LangChain?"}], "stream": false}'
```

Streaming:

```bash
curl -sN -X POST http://localhost:8000/chat/completions \
  -H "Content-Type: application/json" \
  -d '{"messages": [{"role": "user", "content": "What is LangChain?"}], "stream": true}'
```

Pretty Printed Stream:

```bash
curl -sN -X POST http://localhost:8000/chat/completions \
  -H "Content-Type: application/json" \
  -d '{"messages": [{"role": "user", "content": "What is LangChain?"}], "stream": true}' |
   jq -R -r -j --stream 'scan("^data:(.*)")[] | fromjson.choices[0].delta.content // empty'
```

### GET /health

```bash
curl http://localhost:8000/health
```

## How It Works

This agent implements a Retrieval-Augmented Generation (RAG) pattern:

1. **Document Indexing**: Documents are loaded from a text file, split into chunks, and embedded using the configured embedding model (served by the same endpoint as the LLM). The embeddings are stored in a vector database — Milvus Lite locally, pgvector on OpenShift (configurable via `VECTOR_STORE_PROVIDER`).

2. **Query Processing**: When the user asks a question, the agent embeds the query and searches the vector store for the most relevant document chunks.

3. **Augmented Generation**: The retrieved chunks are provided as context to the LLM, which generates an answer grounded in the relevant documents. This reduces hallucination and allows the model to answer questions about your specific data.

The agent uses LangGraph to orchestrate the retrieval and generation steps, and LangChain for the LLM, embeddings, and vector store integrations.

## Behavioral Tests

Behavioral tests validate tool usage, response quality, latency, and reliability against a deployed agent.

```bash
# Set the deployed agent URL
export AGENTIC_RAG_AGENT_URL=https://<your-agent-route>

# Optional: enable MLflow trace enrichment for tool_calls extraction
export MLFLOW_TRACKING_URI=https://<mlflow-route>/mlflow
export MLFLOW_EXPERIMENT_NAME=<experiment>

# Run all behavioral tests
pytest agents/langgraph/templates/agentic_rag/tests/behavioral/ -v

# Run specific test categories
pytest agents/langgraph/templates/agentic_rag/tests/behavioral/ -v -m "agentic_rag and not slow"
```

See `tests/behavioral/` at the repo root for the shared test harness and threshold configuration.

## Resources

- [LangGraph Documentation](https://docs.langchain.com/oss/python/langgraph/overview)
- [LangChain Documentation](https://docs.langchain.com/oss/python/langchain/overview)
- [pgvector Documentation](https://github.com/pgvector/pgvector)
- [Milvus Documentation](https://milvus.io/docs)
- [Deploying in openShell sandbox](../../../../docs/agentic-rag-openshell-sandbox.md) — sandboxed deployment with egress control, auth, and interactive playground
