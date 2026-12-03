"""Vector store abstraction for the agentic_rag kit.

Decouples the vector store from the LLM endpoint: inference and embeddings
come from any OpenAI-compatible endpoint (the RHOAI MaaS gateway in
deployments, Ollama locally), while vectors live in a standalone backend:

- ``pgvector`` — PostgreSQL with the pgvector extension (OpenShift/CI)
- ``milvus``   — Milvus, using an embedded Milvus Lite database file locally

This replaces the previous design that routed vector operations through the
OGX llama-stack ``vector_io`` API on the same endpoint as the LLM; the MaaS
gateway does not serve that API.
"""

from os import getenv
from typing import Any

from langchain_core.embeddings import Embeddings
from langchain_openai import OpenAIEmbeddings

DEFAULT_COLLECTION = "agentic_rag"


def get_embeddings() -> OpenAIEmbeddings:
    """OpenAI-compatible embeddings client pointed at BASE_URL."""
    base_url = getenv("BASE_URL")
    if not base_url:
        raise ValueError("BASE_URL must be set to serve embeddings")
    if not base_url.rstrip("/").endswith("/v1"):
        base_url = base_url.rstrip("/") + "/v1"

    model = getenv("EMBEDDING_MODEL")
    if not model:
        raise ValueError(
            "EMBEDDING_MODEL must be set (an embeddings model id served by BASE_URL)"
        )

    return OpenAIEmbeddings(
        model=model,
        api_key=getenv("API_KEY") or "not-needed-for-local-development",
        base_url=base_url,
        check_embedding_ctx_length=False,  # non-OpenAI models are not in the registry
    )


def _pgvector_connection() -> str:
    """Build a psycopg DSN from POSTGRES_* env vars (repo-wide convention)."""
    host = getenv("POSTGRES_HOST")
    user = getenv("POSTGRES_USER")
    password = getenv("POSTGRES_PASSWORD")
    database = getenv("POSTGRES_DB")
    if not (host and user and database):
        raise ValueError(
            "pgvector requires POSTGRES_HOST, POSTGRES_USER, POSTGRES_PASSWORD"
            " and POSTGRES_DB to be set"
        )
    port = getenv("POSTGRES_PORT", "5432")
    return f"postgresql+psycopg://{user}:{password}@{host}:{port}/{database}"


def get_vector_store(embeddings: Embeddings | None = None) -> Any:
    """Return the configured vector store (pgvector or Milvus)."""
    if embeddings is None:
        embeddings = get_embeddings()

    provider = (getenv("VECTOR_STORE_PROVIDER") or "milvus").strip().lower()
    collection = (getenv("VECTOR_STORE_COLLECTION") or DEFAULT_COLLECTION).strip()

    if provider == "pgvector":
        from langchain_postgres import PGVector

        return PGVector(
            embeddings=embeddings,
            collection_name=collection,
            connection=_pgvector_connection(),
        )

    if provider == "milvus":
        from langchain_milvus import Milvus

        return Milvus(
            embedding_function=embeddings,
            collection_name=collection,
            connection_args={
                "uri": getenv("VECTOR_STORE_PATH", "./data/milvus_lite.db")
            },
        )

    raise ValueError(
        f"Unknown VECTOR_STORE_PROVIDER {provider!r} (expected 'pgvector' or 'milvus')"
    )
