# Local Development

Run agents locally using Ollama for model serving, or connect to any OpenAI-compatible API — including the MaaS gateway on a RHOAI 3.6 cluster.

> **Migrating from OGX:** RHOAI 3.6 removed OGX's public endpoints; the MaaS
> gateway (Praxis) is the supported public entrypoint on-cluster, and local
> development now talks to Ollama directly — the local OGX translation layer is
> no longer needed for standard agents. See [Option C](#option-c-rhoai-maas-gateway)
> for cluster-backed serving and the migration notes below.

**Windows users:** The Makefiles require a bash-compatible shell. Use [WSL](https://learn.microsoft.com/en-us/windows/wsl/install), [Git Bash](https://git-scm.com/install/), or a similar environment.

## Option A: Ollama (fully local)

### 1. Install Ollama

```bash
# macOS
brew install ollama

# Linux
curl -fsSL https://ollama.com/install.sh | sh
```

For other platforms, see the [Ollama docs](https://ollama.com/).

Start the Ollama service (keep this terminal open):

```bash
ollama serve
```

### 2. Pull a Model

```bash
ollama pull llama3.2:3b
```

For RAG agents that need embeddings:

```bash
ollama pull embeddinggemma:latest
```

### 3. Configure and Run an Agent

```bash
cd agents/langgraph/templates/react_agent   # or any other standard agent
make init
make env
```

Edit `.env` — point `BASE_URL` straight at Ollama's OpenAI-compatible API:

```ini
API_KEY=not-needed-for-local-development
BASE_URL=http://localhost:11434/v1
MODEL_ID=llama3.2:3b
```

```bash
make run-app
```

The agent starts on `http://localhost:8000`.

> **Note:** Non-standard agents like `agents/langflow/templates/simple_tool_calling_agent` use different local run commands. Follow the agent-specific README when its Makefile does not provide the standard `make env` / `make run-app` workflow.
>
> **Note for `langgraph/templates/agentic_rag`:** this agent additionally
> needs a vector store server (vector_io API) behind the same endpoint. Its
> local-dev flow keeps the previous local llama-stack/OGX server until its
> MaaS migration lands (tracked separately); see its README.

## Option B: OpenAI-Compatible API

If you have an OpenAI-compatible API endpoint (OpenAI, Azure OpenAI, vLLM, etc.), just point `BASE_URL` and `API_KEY` at it:

```ini
API_KEY=sk-...
BASE_URL=https://api.openai.com/v1
MODEL_ID=gpt-4o
```

## Option C: RHOAI MaaS gateway

To develop locally against a RHOAI 3.6 cluster's served models, use the MaaS
gateway (Praxis) — the same coordinates the kits use when deployed:

```ini
API_KEY=sk-oai-...   # MaaS API key
BASE_URL=https://maas-default-gateway-openshift-ingress.apps.<cluster-domain>/v1
MODEL_ID=publishers/<namespace>/models/<model>
```

Create a key and discover the gateway host and model IDs with:

```bash
oc get route maas-default-gateway -n openshift-ingress -o jsonpath='{.spec.host}{"\n"}'

curl -sk -X POST \
  -H "Authorization: Bearer $(oc whoami -t)" \
  -H 'Content-Type: application/json' \
  -d '{"name":"local-dev","expiresIn":"24h","subscription":"<SUBSCRIPTION>"}' \
  "https://$(oc get route maas-default-gateway -n openshift-ingress \
    -o jsonpath='{.spec.host}')/maas-api/v1/api-keys"

curl -s https://<GATEWAY_HOST>/v1/models -H "Authorization: Bearer $API_KEY"
```

See [llm-d-deployment.md](llm-d-deployment.md#authentication) for the full
authentication walkthrough.

## Testing the Agent

```bash
# Health check
curl http://localhost:8000/health

# Non-streaming
curl -X POST http://localhost:8000/chat/completions \
  -H "Content-Type: application/json" \
  -d '{"messages": [{"role": "user", "content": "Hello!"}], "stream": false}'

# Streaming
curl -sN -X POST http://localhost:8000/chat/completions \
  -H "Content-Type: application/json" \
  -d '{"messages": [{"role": "user", "content": "Hello!"}], "stream": true}'
```

## Running Tests

```bash
cd agents/langgraph/templates/react_agent
make test
```

## Dependencies

All agents use [uv](https://docs.astral.sh/uv/) for dependency management:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

To install an agent's dependencies locally:

```bash
cd agents/langgraph/templates/react_agent
uv pip install -e ".[dev]"
```
