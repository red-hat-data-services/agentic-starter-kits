from typing import Any, Dict, Optional

from langchain_core.tools import tool
from pydantic import BaseModel, Field

from .vector_store import get_vector_store

try:
    import mlflow
    from mlflow.entities import Document as MlflowDocument
except ImportError:
    mlflow = None

# Cache to avoid re-initializing on every tool call
_vector_store_cache = None


def get_retriever_components(base_url: Optional[str] = None) -> Dict[str, Any]:
    """
    Get the vector store used for retrieval.

    Args:
        base_url: unused; kept for backwards compatibility of the call signature.

    Returns:
        Dict containing the vector store.
    """
    global _vector_store_cache

    if _vector_store_cache is None:
        _vector_store_cache = get_vector_store()

    return {"vector_store": _vector_store_cache}


class RetrieverInput(BaseModel):
    """Schema for the retriever tool input."""

    query: str = Field(
        description="The search query describing what information you need to retrieve."
    )


@tool("retriever", args_schema=RetrieverInput)
def retriever_tool(query: str) -> str:
    """
    Search the knowledge base for information relevant to the query.

    Use this tool when you need to find specific information from the knowledge base
    to answer the user's questions accurately.

    Args:
        query: The search query describing what information you need to retrieve.

    Returns:
        Retrieved documents containing relevant information.
    """
    # Handle case where query might be passed as a dict (defensive fix)
    if isinstance(query, dict):
        # Extract the actual query value from the dict
        query = query.get("value", query.get("query", str(query)))

    # Get retriever components
    components = get_retriever_components()
    vector_store = components["vector_store"]

    # Query the vector store; the embeddings client converts the query text
    response = vector_store.similarity_search(query=query, k=5)

    # Format the retrieved documents
    if not response:
        return "No relevant information was found in the provided documents for this query."

    formatted_docs = []
    retriever_docs = []
    for chunk in response:
        # Skip chunks that are empty or just separators/whitespace
        content = (chunk.page_content or "").strip()
        if not content or all(c in "=-_*#|" for c in content):
            continue

        # Extract source from chunk metadata
        source = (chunk.metadata or {}).get("source", "unknown")

        # Format each document with clear separation
        doc_text = f"--- Document {len(formatted_docs) + 1} ---\n"
        doc_text += f"Content: {content}\n"
        doc_text += f"Source: {source}\n"

        formatted_docs.append(doc_text)

        if mlflow:
            retriever_docs.append(
                MlflowDocument(
                    page_content=content,
                    metadata={"source": source},
                )
            )

    # Log RETRIEVER span for MLflow RAG evaluation scorers
    if mlflow and retriever_docs:
        with mlflow.start_span(name="retrieve", span_type="RETRIEVER") as span:
            span.set_inputs({"query": query})
            span.set_outputs(retriever_docs)

    # If all chunks were filtered out, return no information message
    if not formatted_docs:
        return "No relevant information was found in the provided documents for this query."

    return "\n\n".join(formatted_docs)
