<div style="text-align: center;">

![OpenAI Logo](/images/openai_logo.svg)

# Pure Responses Agent

</div>

---

## What this agent does

Minimal agent with no framework: only the OpenAI Python client and an Action/Observation loop with tools. Targets the
[OpenAI Responses API](https://developers.openai.com/api/reference/resources/responses/methods/create) — works with OpenAI or any
endpoint that serves it. Chat Completions-only endpoints also work: when `/v1/responses` returns HTTP 400 or 404, the
agent automatically retries over `POST /v1/chat/completions` (see the fallback notes in
[LLM API Surfaces](../../../../docs/llm-api-surfaces.md)).

### How the loop reads the model's output

The system prompt in `src/openai_responses_agent/agent.py` teaches the model a plain-text format, and `query()` acts on it:

- Each line that starts with `Action: tool_name("arg")` runs that tool. Leading indentation is ignored, and one turn may
  contain several `Action:` lines; their results come back together as one `Observation:`.
- A reply with no `Action:` line ends the loop. If it has an `Answer:` line, `query()` returns the text from that line on
  (so a `Thought:` line before it is dropped); otherwise it returns the whole reply. Scanning for actions stops at the
  first `Answer:` line, so an action quoted inside an answer does not run.
- Lines inside a fenced code block (between ```` ``` ```` lines) are quoted text, so an `Action:` or `Answer:` line there
  is ignored. A line of inline code such as ```` ```name``` ```` opens no block, and a block closes only on a bare fence at
  least as long as the one that opened it. If a reply's only `Action:` lines are quoted, none run and a warning is logged.

With the bundled tools, the prompt asks for `search_price` when a question mentions prices, `search_reviews` when it
mentions reviews, ratings or quality, and both when it asks which product or brand is better or the better value. These
rules and the example sessions are included only when both `search_price` and `search_reviews` are registered. If you
also register your own tools, the rule for questions that are not about products says only that they need no
`search_price` or `search_reviews` actions, so your tools stay usable. With only other tools, the prompt lists their
source and describes the `Action:` and `Answer:` format without examples. Either way, add rules and examples for your
tools in `setup_system_prompt()`.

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

> **Note:** This agent uses the [OpenAI Responses API](https://developers.openai.com/api/reference/resources/responses/methods/create),
> which is specific to OpenAI. It does not use Ollama or OGX for local model serving. See
> [LLM API Surfaces](../../../../docs/llm-api-surfaces.md) for how the Responses API compares to Chat Completions and
> Messages, including this agent's automatic fallback to Chat Completions.

### Initiating base

`make init` creates a `.env` file from `.env.example`. Set your environment variables in the `.env` file.

```bash
cd agents/vanilla_python/templates/openai_responses_agent
make init
```

### Tracing (optional)

Tracing is optional. If MLflow tracing is required, enable it by uncommenting and setting the following environment variables in the `.env` file.

#### Tracing with a local MLflow server

```ini
MLFLOW_TRACKING_URI="http://localhost:5000"
MLFLOW_EXPERIMENT_NAME="openai-responses-agent"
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
MLFLOW_EXPERIMENT_NAME="openai-responses-agent"
MLFLOW_TRACKING_INSECURE_TLS="true"
MLFLOW_WORKSPACE="default"
```

**Notes:**

- `MLFLOW_TRACKING_URI` - URL of your MLflow server. For local development, use `http://localhost:5000`. If using MLflow on an OpenShift cluster, replace `<openshift-dashboard-url>` with your cluster's data science gateway URL.
- `MLFLOW_TRACKING_TOKEN` - Required for OpenShift only. Your OpenShift authentication token, obtained from the OpenShift console.
- `MLFLOW_EXPERIMENT_NAME` - A descriptive name for your experiment (e.g., "OpenAI Responses Demo")
- `MLFLOW_TRACKING_INSECURE_TLS` - Required for OpenShift only. Set to `"true"` if your cluster does not use trusted certificates.
- `MLFLOW_WORKSPACE` - Required for OpenShift only. Project name.

- Tracing is optional; if you do not set `MLFLOW_TRACKING_URI`, the application will run without MLflow logging.

- If `MLFLOW_TRACKING_URI` is set, the application will attempt to connect to the MLflow server at startup. If the server is unreachable, the application will log a warning and continue running without tracing.

- You can control how long the application waits for the MLflow server by setting `MLFLOW_HEALTH_CHECK_TIMEOUT` (in seconds, default: `5`).

### Creating environment

Now you will remove old .venv and create new. Next dependencies will be installed.

```bash
make env
```

### Run the interactive web application

> **Keep this terminal open** – the app needs to keep running.
> You should see output indicating the app started on `http://localhost:8000`.

```bash
cd agents/vanilla_python/templates/openai_responses_agent
make run-app           # fails if port is already in use and print steps TO-DO
```

### Interactive CLI

For terminal-based testing without a browser:

```bash
cd agents/vanilla_python/templates/openai_responses_agent
make run-cli
```

This launches an interactive prompt where you can pick predefined questions or type your own. Tool calls and results are
displayed inline with colored output.

## Deploying to OpenShift

### Setup

```bash
cd agents/vanilla_python/templates/openai_responses_agent
make init
```

### Configuration

Edit `.env` with your model endpoint and container image:

```ini
API_KEY = your-openai-api-key
BASE_URL = https://api.openai.com/v1
MODEL_ID = gpt-4o-mini
CONTAINER_IMAGE = quay.io/your-username/openai-responses-agent:latest
```

**Notes:**

- `API_KEY` - your OpenAI API key (or `not-needed` for local OGX)
- `BASE_URL` - should end with `/v1`. For local OGX, use `http://localhost:8321/v1`
- `MODEL_ID` - model identifier available on your endpoint
  - **Local OGX:** requires `ollama/` prefix (e.g., `ollama/Llama3.1:8B`)
  - **Cluster deployment:** discover available models via `curl $BASE_URL/models` or check your model serving dashboard
- `CONTAINER_IMAGE` – full image path where the agent container will be pushed and pulled from. The image is built
  locally, pushed to this registry, and then deployed to OpenShift.

  Format: `<registry>/<namespace>/<image-name>:<tag>`

  Examples:

  - Quay.io: `quay.io/your-username/openai-responses-agent:latest`
  - Docker Hub: `docker.io/your-username/openai-responses-agent:latest`
  - GHCR: `ghcr.io/your-org/openai-responses-agent:latest`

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
oc get route openai-responses-agent -o jsonpath='{.spec.host}'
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

## API Endpoints

### POST /chat/completions

Non-streaming:

```bash
curl -X POST http://localhost:8000/chat/completions \
  -H "Content-Type: application/json" \
  -d '{"messages": [{"role": "user", "content": "How much does a Lenovo Laptop cost and what are the reviews?"}], "stream": false}'
```

Streaming:

```bash
curl -sN -X POST http://localhost:8000/chat/completions \
  -H "Content-Type: application/json" \
  -d '{"messages": [{"role": "user", "content": "How much does a Lenovo Laptop cost and what are the reviews?"}], "stream": true}'
```

Each tool call the agent makes arrives as its own chunk, before the chunk with the answer text:

- A tool call is one entry in `delta.tool_calls`, with a unique `id` (`call_...`) and an `index` that starts at 0 and
  goes up by one for each call in the response, across loop turns. Clients that merge tool-call deltas by `index` keep
  every call separate.
- When the tool runs, its output follows in a chunk with `delta.role` set to `tool` and `delta.tool_call_id` set to that call's `id`,
  so two calls to the same tool can be told apart.

Pretty Printed Stream:

```bash
curl -sN -X POST http://localhost:8000/chat/completions \
  -H "Content-Type: application/json" \
  -d '{"messages": [{"role": "user", "content": "How much does a Lenovo Laptop cost and what are the reviews?"}], "stream": true}' |
   jq -R -r -j 'scan("^data:(.*)") | .[0] | select(. != " [DONE]") | fromjson.choices[0].delta.content // empty'
```

### GET /health

```bash
curl http://localhost:8000/health
```

## Resources

- [OpenAI Python Client](https://github.com/openai/openai-python)
- [OpenAI Responses API](https://developers.openai.com/api/reference/resources/responses/methods/create)
