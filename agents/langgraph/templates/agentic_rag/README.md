<div style="text-align: center;">

![LangGraph Logo](/images/langgraph_logo.svg)

# RAG Agent

</div>

---

## What this agent does

RAG (Retrieval-Augmented Generation) agent that indexes documents in a vector store and retrieves relevant
chunks to augment the LLM's answers with your own data. Built with LangGraph, LangChain, and OGX.
Supports Milvus Lite (local) and pgvector (OpenShift) as vector store backends.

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

> **Note:** OGX's public endpoints were removed in RHOAI 3.6. The other LangGraph kits in this repo now talk
> to Ollama directly for local development, but this kit needs a vector store (vector_io API) behind the same
> endpoint, which the RHOAI MaaS gateway does not serve. Its local flow therefore keeps the local llama-stack
> (OGX) server until its MaaS migration lands (a follow-up to RHAI-57246; blocked on the gateway serving
> vector_io).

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
EMBEDDING_MODEL=ollama/embeddinggemma:latest
EMBEDDING_DIMENSION=768
VECTOR_STORE_ID=
VECTOR_STORE_PROVIDER=milvus
VECTOR_STORE_PATH=/absolute/path/to/milvus_data/milvus_lite.db
DOCS_TO_LOAD=./data/sample_knowledge.txt
```

**Notes:**

- `EMBEDDING_MODEL` - Model used for generating document embeddings. For local use with Ollama, pull the model first: `ollama pull embeddinggemma:latest`
- `EMBEDDING_DIMENSION` - Dimension of the embedding vectors (default: `768`). Must match the embedding model's output dimension.
- `VECTOR_STORE_ID` - Identifier for the vector store collection. If left empty, a new collection will be created when loading documents.
- `VECTOR_STORE_PROVIDER` - Vector store backend: `milvus` for local development (default), `pgvector` for OpenShift deployments.
- `VECTOR_STORE_PATH` - Absolute path where the Milvus Lite database will be stored. Not used when `VECTOR_STORE_PROVIDER=pgvector`.
- `DOCS_TO_LOAD` - Path to the text file containing documents to load into the vector store. A sample file is provided at `./data/sample_knowledge.txt`.

### Setup Ollama

This will install ollama if it is not installed already. Then pull needed models for local work.
The default model is `llama3.1:8b`. To use a different model, pass `MODEL=`:
`make ollama MODEL=llama3.2:3b`

This also pulls the embedding model (`embeddinggemma:latest`) required for RAG.

```bash
make ollama
```

### Run OGX server

> **Keep this terminal open** – the server needs to keep running.
> You should see output indicating the server started on `http://localhost:8321`.

```bash
make ogx-server
```

### Load documents into vector store

Before running the agent, you need to load documents into the vector store.

If you do not have a `VECTOR_STORE_ID`, you can create one by running the document loader:

```bash
make load-docs
```

This will:

- Read documents from the file specified in `DOCS_TO_LOAD`
- Split documents into chunks (512 characters with 128 overlap by default)
- Generate embeddings using the model specified in `EMBEDDING_MODEL`
- Create a new vector store (using `VECTOR_STORE_PROVIDER`, defaults to `milvus` for local)
- Store chunks in the vector store
- Automatically write the new `VECTOR_STORE_ID` back to your `.env` file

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

#### Using an OGX server on the cluster

If an OGX server is already deployed on the cluster, use its external route URL so both LLM and vector store operations go through OGX:

```ini
API_KEY=not-needed
BASE_URL=https://ogx-route-host/v1
MODEL_ID=vllm/qwen2-5-7b-instruct
CONTAINER_IMAGE=quay.io/your-username/langgraph-agentic-rag:latest

# RAG Configuration
EMBEDDING_MODEL=sentence-transformers/nomic-ai/nomic-embed-text-v1.5
EMBEDDING_DIMENSION=768
VECTOR_STORE_ID=
VECTOR_STORE_PROVIDER=pgvector
DOCS_TO_LOAD=./data/sample_knowledge.txt
```

To discover the OGX route URL and available models on your cluster:

```bash
# Pick the OGX route you want to use
oc get route -A | rg ogx

# Check available models
curl -s https://<route-host>/v1/models | python3 -m json.tool
```

**Notes:**

- `API_KEY` - your API key or contact your cluster administrator. Use `not-needed` for OGX servers that don't require auth.
- `BASE_URL` - should end with `/v1`. For local OGX, use `http://localhost:8321/v1`. For OGX on the cluster, use the external route URL.
- `MODEL_ID` - model identifier available on your endpoint
  - **Local OGX:** requires `ollama/` prefix (e.g., `ollama/Llama3.1:8B`)
  - **Cluster deployment:** discover available models via `curl $BASE_URL/models` (see example above) and use the exact value OGX returns, such as `vllm/qwen2-5-7b-instruct`
- `VECTOR_STORE_PROVIDER` - vector store backend configured in your OGX server. Use `pgvector` or `milvus` depending on your OGX deployment.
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

Before deploying the agent, load documents into the OGX vector store. Run the loader script
locally, pointing it at the OGX server's external route (the same `BASE_URL` used in your `.env`):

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

1. **Document Indexing**: Documents are loaded from a text file, split into chunks, and embedded using the configured embedding model. The embeddings are stored in a vector database via OGX (supports Milvus and pgvector backends, configurable via `VECTOR_STORE_PROVIDER`).

2. **Query Processing**: When the user asks a question, the agent searches the vector store through OGX for the most relevant document chunks.

3. **Augmented Generation**: The retrieved chunks are provided as context to the LLM, which generates an answer grounded in the relevant documents. This reduces hallucination and allows the model to answer questions about your specific data.

The agent uses LangGraph to orchestrate the retrieval and generation steps, LangChain for the LLM integration, and OGX for vector store operations.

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
- [OGX Documentation](https://ogx-ai.github.io/docs)
- [Milvus Documentation](https://milvus.io/docs)
- [Deploying in openShell sandbox](../../../../docs/agentic-rag-openshell-sandbox.md) — sandboxed deployment with egress control, auth, and interactive playground
