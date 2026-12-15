<div style="text-align: center;">

![LangGraph Logo](/images/langgraph_logo.svg)

# ReACT Agent with Database Memory

</div>

---

## What this agent does

ReAct agent with PostgreSQL-based conversation memory. It reasons and calls tools step by step (like the base ReAct
agent), but stores all conversation history in a PostgreSQL database using thread IDs so conversations persist across
sessions. Built with LangGraph, LangChain, and `langgraph-checkpoint-postgres`.

Key features:

- **Thread-based persistence** -- each conversation is identified by a unique `thread_id`
- **FIFO message trimming** -- only the most recent messages (default: 5) are sent to the LLM, keeping context windows
  manageable
- **Auto-managed schema** -- PostgreSQL tables are created automatically on first run via LangGraph's `PostgresSaver`
  checkpointer

---

## Prerequisites

- [uv](https://docs.astral.sh/uv/) -- Python package manager
- [Podman](https://podman.io/) or [Docker](https://www.docker.com/) -- for local container builds (Option A)
- [oc](https://docs.redhat.com/en/documentation/openshift_container_platform/latest/html/cli_tools/openshift-cli-oc#cli-getting-started) -- for
  OpenShift deployment
- [Helm](https://helm.sh/) -- for deploying to Kubernetes/OpenShift
- [GNU Make](https://www.gnu.org/software/make/) and a bash-compatible shell -- on Windows,
  use [WSL](https://learn.microsoft.com/en-us/windows/wsl/install) (recommended)
  or [Git Bash](https://git-scm.com/install/)
- **PostgreSQL 14+** -- managed service or local instance (see setup below)

## Local Development

### Initiating base

`make init` creates a `.env` file from `.env.example`. Set your environment variables in the `.env` file.

```bash
cd agents/langgraph/templates/react_with_database_memory
make init
```

### Creating environment

Now you will remove old .venv and create new. Next dependencies will be installed.

```bash
make env
```

### Tracing (optional)

Tracing is optional. If MLflow tracing is required, enable it by uncommenting and setting the following environment variables in the `.env` file.

#### Tracing with a local MLflow server

```ini
MLFLOW_TRACKING_URI="http://localhost:5000"
MLFLOW_EXPERIMENT_NAME="langgraph-db-memory-agent"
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
MLFLOW_EXPERIMENT_NAME="langgraph-db-memory-agent"
MLFLOW_TRACKING_INSECURE_TLS="true"
MLFLOW_WORKSPACE="default"
```

**Notes:**

- `MLFLOW_TRACKING_URI` - URL of your MLflow server. For local development, use `http://localhost:5000`. If using MLflow on an OpenShift cluster, replace `<openshift-dashboard-url>` with your cluster's data science gateway URL.
- `MLFLOW_TRACKING_TOKEN` - Required for OpenShift only. Your OpenShift authentication token, obtained from the OpenShift console.
- `MLFLOW_EXPERIMENT_NAME` - A descriptive name for your experiment (e.g., "LangGraph DB Memory Demo")
- `MLFLOW_TRACKING_INSECURE_TLS` - Required for OpenShift only. Set to `"true"` if your cluster does not use trusted certificates.
- `MLFLOW_WORKSPACE` - Required for OpenShift only. Project name.

- Tracing is optional; if you do not set `MLFLOW_TRACKING_URI`, the application will run without MLflow logging.

- If `MLFLOW_TRACKING_URI` is set, the application will attempt to connect to the MLflow server at startup. If the server is unreachable, the application will log a warning and continue running without tracing.

- You can control how long the application waits for the MLflow server by setting `MLFLOW_HEALTH_CHECK_TIMEOUT` (in seconds, default: `5`).

### PostgreSQL Configuration

This agent requires a PostgreSQL database for conversation persistence. Add the following to your `.env`:

```ini
POSTGRES_HOST=localhost
POSTGRES_PORT=5432
POSTGRES_DB=agent_memory
POSTGRES_USER=postgres
POSTGRES_PASSWORD=your_password_here
```

| Variable            | Description                            | Example         |
|---------------------|----------------------------------------|-----------------|
| `POSTGRES_HOST`     | Database hostname                      | `localhost`     |
| `POSTGRES_PORT`     | Database port                          | `5432`          |
| `POSTGRES_DB`       | Database name for conversation history | `agent_memory`  |
| `POSTGRES_USER`     | Database username                      | `postgres`      |
| `POSTGRES_PASSWORD` | Database password                      | (your password) |

**Setting up a local PostgreSQL instance:**

Option 1 -- Docker/Podman:

```bash
docker run --name postgres-agent \
  -e POSTGRES_PASSWORD=mypassword \
  -e POSTGRES_DB=agent_memory \
  -p 5432:5432 \
  -d postgres:16
```

Option 2 -- Local PostgreSQL (macOS):

```bash
brew install postgresql@16
brew services start postgresql@16
createdb agent_memory
```

The database tables are created automatically on first run -- no manual schema setup is needed.

### Setup Ollama

This will install ollama if it is not installed already. Then pull needed models for local work.
The default model is `llama3.1:8b`. To use a different model, pass `MODEL=`:
`make ollama MODEL=llama3.2:3b`

```bash
make ollama
```

### Model endpoint (Ollama)

For local development, the agent talks to Ollama directly — Ollama serves an OpenAI-compatible API.
The default `BASE_URL` in `.env.example` is `http://localhost:11434/v1`.

If Ollama is not already running (`make ollama` starts it in the background):

> **Keep this terminal open** – the server needs to keep running.
> You should see output indicating the server started on `http://localhost:11434`.

```bash
ollama serve
```

### Run the interactive web application

> **Keep this terminal open** – the app needs to keep running.
> You should see output indicating the app started on `http://localhost:8000`.

```bash
cd agents/langgraph/templates/react_with_database_memory
make run-app           # fails if port is already in use and print steps TO-DO
```

### Interactive CLI

For terminal-based testing without a browser:

```bash
cd agents/langgraph/templates/react_with_database_memory
make run-cli
```

This launches an interactive prompt where you can pick predefined questions or type your own. Tool calls and results are
displayed inline with colored output. Your `thread_id` is shown at startup so you can resume conversations later.

## Deploying to OpenShift

### Setup

```bash
cd agents/langgraph/templates/react_with_database_memory
make init
```

### Configuration

Edit `.env` with your model endpoint, PostgreSQL credentials, and container image:

```ini
API_KEY = sk-oai-...
BASE_URL = https://maas-default-gateway-openshift-ingress.apps.<cluster-domain>/v1
MODEL_ID = publishers/redhat-ods-applications/models/qwen/Qwen2.5-0.5B-Instruct
CONTAINER_IMAGE = quay.io/your-username/langgraph-db-memory-agent:latest

POSTGRES_HOST = your-postgres-host.com
POSTGRES_PORT = 5432
POSTGRES_DB = agent_memory
POSTGRES_USER = your_db_user
POSTGRES_PASSWORD = your_db_password
```

**Notes:**

- `API_KEY` - your API key (for the RHOAI MaaS gateway, a MaaS API key like `sk-oai-...`) or contact your cluster administrator
- `BASE_URL` - should end with `/v1`. For local development, use `http://localhost:11434/v1` (Ollama). For RHOAI, use the MaaS gateway: `https://maas-default-gateway-openshift-ingress.apps.<cluster-domain>/v1`
- `MODEL_ID` - model identifier available on your endpoint
  - **Local development:** plain Ollama tag (e.g., `llama3.1:8b`)
  - **RHOAI (MaaS gateway):** discover available models via `curl $BASE_URL/models` and use the canonical model ID, e.g. `publishers/redhat-ods-applications/models/qwen/Qwen2.5-0.5B-Instruct`
- `CONTAINER_IMAGE` -- full image path where the agent container will be pushed and pulled from. The image is built
  locally, pushed to this registry, and then deployed to OpenShift.

  Format: `<registry>/<namespace>/<image-name>:<tag>`

  Examples:

  - Quay.io: `quay.io/your-username/langgraph-db-memory-agent:latest`
  - Docker Hub: `docker.io/your-username/langgraph-db-memory-agent:latest`
  - GHCR: `ghcr.io/your-org/langgraph-db-memory-agent:latest`

  > **Note:** OpenShift must be able to pull the container image. Make the image **public**, or configure
  an [image pull secret](https://docs.redhat.com/en/documentation/openshift_container_platform/latest/html/images/managing-images#using-image-pull-secrets)
  for private registries.

- `POSTGRES_HOST` - PostgreSQL database hostname (must be accessible from the cluster)
- `POSTGRES_PASSWORD` - stored as a Kubernetes secret (never in plain-text manifests)

### PostgreSQL on OpenShift

The agent needs a PostgreSQL database accessible from the cluster. Choose one of the options below.

#### Option A: Deploy PostgreSQL using the provided Helm chart

A reusable PostgreSQL chart is available at [`components/postgresql/`](../../../../components/postgresql/).

```bash
# From the repository root
helm install postgresql components/postgresql/ \
  --set auth.password=<your-password>
```

This creates a PostgreSQL service at `postgresql:5432` in the current namespace. Set the agent's
`.env` accordingly:

```ini
POSTGRES_HOST=postgresql
POSTGRES_PORT=5432
POSTGRES_DB=agent_memory
POSTGRES_USER=agent
POSTGRES_PASSWORD=<your-password>
```

See the [component README](../../../../components/postgresql/README.md) for full configuration
options (storage size, custom StorageClass, resource limits, etc.).

#### Option B: Use an existing PostgreSQL instance

If PostgreSQL is already running in your cluster or available externally, point the agent's env
vars at it directly:

```ini
POSTGRES_HOST=my-existing-postgres.other-namespace.svc.cluster.local
POSTGRES_PORT=5432
POSTGRES_DB=agent_memory
POSTGRES_USER=myuser
POSTGRES_PASSWORD=mypassword
```

For cross-namespace access, use the fully qualified service DNS:
`<service-name>.<namespace>.svc.cluster.local`.

> **Note:** The agent auto-creates its checkpoint tables on first run via LangGraph's
> `PostgresSaver` — no manual schema setup is needed regardless of which option you choose.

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
oc get route langgraph-db-memory-agent -o jsonpath='{.spec.host}'
```

#### Remove deployment (`make undeploy`)

```bash
make undeploy
```

See [OpenShift Deployment](../../../../docs/openshift-deployment.md) for more details.

## Tests

### Unit tests

```bash
make test
```

### Behavioral tests

Behavioral tests validate tool selection, response quality, latency, and reliability against a live agent. They require MLflow tracing to extract tool_calls from trace spans.

```bash
DB_MEMORY_AGENT_URL=https://<agent-route> \
MLFLOW_TRACKING_URI=<mlflow-uri> \
MLFLOW_EXPERIMENT_NAME=<experiment> \
MLFLOW_TRACKING_TOKEN=$(oc whoami -t) \
pytest tests/behavioral/ -v
```

Skip slow pass@k tests with `-m "not slow"`.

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

1. Add your golden queries and expectations to `evaluation/eval_data.yaml`. Keep queries single-turn — each one starts a fresh conversation thread, so there is no prior context for the agent's database-backed memory to draw on.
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

   Request/trace timeouts and poll interval are configurable via `EVAL_REQUEST_TIMEOUT`, `EVAL_TRACE_TIMEOUT`, and `EVAL_POLL_INTERVAL` (all in seconds, default `60`/`60`/`4`) if the defaults don't fit your environment.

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

#### Use-case Scorers

Add scorers specific to your agent's domain. Like core scorers, these can come from MLflow, third-party MLflow integrations, or custom definitions in `scorers.py`. Each entry needs a `name` and `module`:

```yaml
use_case:
  # MLflow scorer
  - name: RetrievalGroundedness
    module: mlflow.genai.scorers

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
  - "The response should cite sources when available"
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
  -d '{"messages": [{"role": "user", "content": "I will tell you a story about blue eyed Johnny! He liked ice creams. End."}], "stream": false, "thread_id": "test-conversation-1"}'
```

Continue the conversation with the same `thread_id`:

```bash
curl -X POST http://localhost:8000/chat/completions \
  -H "Content-Type: application/json" \
  -d '{"messages": [{"role": "user", "content": "What did we talk about?"}], "stream": false, "thread_id": "test-conversation-1"}'
```

Streaming:

```bash
curl -sN -X POST http://localhost:8000/chat/completions \
  -H "Content-Type: application/json" \
  -d '{"messages": [{"role": "user", "content": "What did we talk about?"}], "stream": true, "thread_id": "test-conversation-1"}'
```

Pretty Printed Stream:

```bash
curl -sN -X POST http://localhost:8000/chat/completions \
  -H "Content-Type: application/json" \
  -d '{"messages": [{"role": "user", "content": "What is the best cluster hosting service?"}], "stream": true}' |
   jq -R -r -j --stream 'scan("^data:(.*)")[] | fromjson.choices[0].delta.content // empty'
```

**Note:** The `thread_id` field is optional. When omitted, the agent runs without persistence (no conversation history
is saved). When provided, messages are stored in PostgreSQL and retrieved on subsequent requests with the same
`thread_id`.

### GET /health

```bash
curl http://localhost:8000/health
```

## Architecture

This agent combines three key components:

1. **LangGraph ReACT Agent** -- reasoning and action loop with tool calling
2. **PostgresSaver Checkpointer** -- persistent conversation memory in PostgreSQL
3. **ChatOpenAI** -- OpenAI-compatible LLM client (connects to any OpenAI-compatible endpoint)

```text
User Input --> LangGraph Agent --> ChatOpenAI --> LLM (Ollama/OpenAI)
                   |                               |
            PostgreSQL <-- PostgresSaver <-- Messages & State
```

**Message Flow:**

1. User sends message with optional `thread_id`
2. Agent loads conversation history from PostgreSQL (if thread exists)
3. FIFO trimmer keeps only the last 5 messages for the LLM context window
4. Agent processes with ReACT loop (reason, act, observe)
5. New messages saved to PostgreSQL
6. Response returned to user

**Customization:**

Edit `src/react_with_database_memory/agent.py`:

```python
# Change context window size (default: 5 messages)
max_messages_in_context = 10  # Keep last 10 messages

# Change default system prompt
default_system_prompt = "You are a specialized assistant..."
```

### Inspecting Conversation History

To list all stored threads or view messages in a specific thread:

1. Edit `examples/query_existing_deployment.py`
2. To list all threads, leave `thread_id` empty:

   ```python
   thread_id = ""
   ```

   To view messages for a specific thread, set it:

   ```python
   thread_id = "123e4567-e89b-12d3-a456-426614174000"
   ```

3. Run the script:

   ```bash
   uv run python examples/query_existing_deployment.py
   ```

### Deleting Thread History

To permanently delete a conversation thread (or all threads), use the provided script:

1. Edit `examples/clear_thread_history.py`
2. To delete a specific thread, set the `thread_id`:

   ```python
   thread_id = "123e4567-e89b-12d3-a456-426614174000"
   ```

   To delete **all** threads, leave it empty:

   ```python
   thread_id = ""
   ```

3. Run the script:

   ```bash
   uv run python examples/clear_thread_history.py
   ```

## Resources

- [LangGraph Documentation](https://docs.langchain.com/oss/python/langgraph/overview)
- [LangGraph Checkpointers](https://docs.langchain.com/oss/python/langgraph/persistence)
- [LangChain Documentation](https://docs.langchain.com/oss/python/langchain/overview)
- [RHOAI MaaS guide](https://rh-aiservices-bu.github.io/rhoai-maas-guide/)
- [PostgreSQL Documentation](https://www.postgresql.org/docs/)
