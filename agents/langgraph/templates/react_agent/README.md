<div style="text-align: center;">

![LangGraph Logo](/images/langgraph_logo.svg)

# ReACT Agent

</div>

---

## What this agent does

General-purpose agent using a ReAct loop: it reasons and calls tools (e.g. search, math) step by step. Built with
LangGraph and LangChain. It talks to its model over the OpenAI Chat Completions API — see
[LLM API Surfaces](../../../../docs/llm-api-surfaces.md) for how that compares to the Responses and Messages APIs.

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

### Initiating base

`make init` creates a `.env` file from `.env.example`. Set your environment variables in the `.env` file.

```bash
cd agents/langgraph/templates/react_agent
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
MLFLOW_EXPERIMENT_NAME="langgraph-react-agent"
MLFLOW_HTTP_REQUEST_TIMEOUT=2
MLFLOW_HTTP_REQUEST_MAX_RETRIES=0
```

Then start the MLflow server in a separate terminal:

```bash
# Start the MLflow server
cd agents/langgraph/templates/react_agent
uv run --extra tracing mlflow server --port 5000
```

When `MLFLOW_TRACKING_URI` is set, `make run-app` and `make run-cli` will automatically install the tracing dependency.

#### Tracing with MLflow on OpenShift (RHOAI)

See `.env.example` for the supported configurations (local dev with manual token, in-pod with K8s service account auth). For TLS, authentication, and RBAC setup, see [MLflow on OpenShift: Authentication and TLS](../../../../docs/mlflow-openshift-auth-and-tls.md).

**Notes:**

- Tracing is optional; if you do not set `MLFLOW_TRACKING_URI`, the application will run without MLflow logging.

- If `MLFLOW_TRACKING_URI` is set, the application will attempt to connect to the MLflow server at startup. If the server is unreachable, the application will log a warning and continue running without tracing.

- You can control how long the application waits for the MLflow server by setting `MLFLOW_HEALTH_CHECK_TIMEOUT` (in seconds, default: `5`).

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
cd agents/langgraph/templates/react_agent
make run-app           # fails if port is already in use and print steps TO-DO
```

### Interactive CLI

For terminal-based testing without a browser:

```bash
cd agents/langgraph/templates/react_agent
make run-cli
```

This launches an interactive prompt where you can pick predefined questions or type your own. Tool calls and results are
displayed inline with colored output.

## Deploying to OpenShift

### Setup

```bash
cd agents/langgraph/templates/react_agent
make init
```

### Configuration

Edit `.env` with your model endpoint and container image:

```ini
API_KEY = sk-oai-...
BASE_URL = https://maas-default-gateway-openshift-ingress.apps.<cluster-domain>/v1
MODEL_ID = publishers/redhat-ods-applications/models/qwen/Qwen2.5-0.5B-Instruct
CONTAINER_IMAGE = quay.io/your-username/langgraph-react-agent:latest
```

**Notes:**

- `API_KEY` - your API key (for the RHOAI MaaS gateway, a MaaS API key like `sk-oai-...`) or contact your cluster administrator
- `BASE_URL` - should end with `/v1`. For local development, use `http://localhost:11434/v1` (Ollama). For RHOAI, use the MaaS gateway: `https://maas-default-gateway-openshift-ingress.apps.<cluster-domain>/v1`
- `MODEL_ID` - model identifier available on your endpoint
  - **Local development:** plain Ollama tag (e.g., `llama3.1:8b`)
  - **RHOAI (MaaS gateway):** discover available models via `curl $BASE_URL/models` and use the canonical model ID, e.g. `publishers/redhat-ods-applications/models/qwen/Qwen2.5-0.5B-Instruct`
- `CONTAINER_IMAGE` – full image path where the agent container will be pushed and pulled from. The image is built
  locally, pushed to this registry, and then deployed to OpenShift.

  Format: `<registry>/<namespace>/<image-name>:<tag>`

  Examples:

  - Quay.io: `quay.io/your-username/langgraph-react-agent:latest`
  - Docker Hub: `docker.io/your-username/langgraph-react-agent:latest`
  - GHCR: `ghcr.io/your-org/langgraph-react-agent:latest`

  > **Note:** OpenShift must be able to pull the container image. Make the image **public**, or configure
  an [image pull secret](https://docs.redhat.com/en/documentation/openshift_container_platform/latest/html/images/managing-images#using-image-pull-secrets)
  for private registries.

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

No Podman, Docker, or registry account needed — just the `oc` CLI.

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
oc get route langgraph-react-agent -o jsonpath='{.spec.host}'
```

#### Remove deployment (`make undeploy`)

```bash
make undeploy
```

See [OpenShift Deployment](../../../../docs/openshift-deployment.md) for more details.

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
   from mlflow.genai.scorers import scorer

   @scorer
   def my_domain_scorer(request, response, expected_facts=None):
       """Check domain-specific quality criteria."""
       # Your scoring logic here
       return {"score": 1.0, "rationale": "Meets criteria"}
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
  -d '{"messages": [{"role": "user", "content": "What is the best cluster hosting service?"}], "stream": false}'
```

Streaming:

```bash
curl -sN -X POST http://localhost:8000/chat/completions \
  -H "Content-Type: application/json" \
  -d '{"messages": [{"role": "user", "content": "What is the best cluster hosting service?"}], "stream": true}'
```

Pretty Printed Stream:

```bash
curl -sN -X POST http://localhost:8000/chat/completions \
  -H "Content-Type: application/json" \
  -d '{"messages": [{"role": "user", "content": "What is the best cluster hosting service?"}], "stream": true}' |
   jq -R -r -j --stream 'scan("^data:(.*)")[] | fromjson.choices[0].delta.content // empty'
```

### GET /health

```bash
curl http://localhost:8000/health
```

## Resources

- [LangGraph Documentation](https://docs.langchain.com/oss/python/langgraph/overview)
- [LangChain Documentation](https://docs.langchain.com/oss/python/langchain/overview)
- [RHOAI MaaS guide](https://rh-aiservices-bu.github.io/rhoai-maas-guide/)
- [Ollama Documentation](https://docs.ollama.com)
