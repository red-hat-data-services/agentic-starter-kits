import os
import sys
from unittest.mock import Mock, patch

import pytest
import src.agentic_rag.tools as tools_module

# Add parent directory to path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from langchain_core.documents import Document
from src.agentic_rag.tools import (
    RetrieverInput,
    get_retriever_components,
    retriever_tool,
)


def _document(content: str, source: str = "unknown") -> Document:
    return Document(page_content=content, metadata={"source": source})


def test_retriever_tool_exists():
    """Test that the retriever tool is properly defined."""
    assert retriever_tool is not None
    assert retriever_tool.name == "retriever"
    assert retriever_tool.description is not None


def test_retriever_input_schema():
    """Test that the RetrieverInput schema is properly defined."""
    schema = RetrieverInput(query="test query")
    assert schema.query == "test query"


@patch("src.agentic_rag.tools.get_retriever_components")
def test_retriever_tool_invoke_with_string_query(mock_get_components):
    """Test that the retriever tool can be invoked with a string query."""
    # Mock the vector store and its similarity search response
    mock_vector_store = Mock()
    mock_vector_store.similarity_search.return_value = [
        _document(
            "LangGraph is a library for building stateful, multi-actor applications with LLMs.",
            source="langgraph_docs.txt",
        )
    ]

    mock_get_components.return_value = {"vector_store": mock_vector_store}

    # Invoke the tool
    query = "What is LangGraph?"
    result = retriever_tool.invoke({"query": query})

    # Assertions
    assert isinstance(result, str)
    assert len(result) > 0
    assert "LangGraph" in result
    assert "Document 1" in result
    assert "Source:" in result

    # Verify the vector store was queried correctly
    mock_vector_store.similarity_search.assert_called_once_with(query=query, k=5)


@patch("src.agentic_rag.tools.get_retriever_components")
def test_retriever_tool_no_results(mock_get_components):
    """Test retriever tool behavior when no results are found."""
    mock_vector_store = Mock()
    mock_vector_store.similarity_search.return_value = []

    mock_get_components.return_value = {"vector_store": mock_vector_store}

    # Invoke the tool
    result = retriever_tool.invoke({"query": "nonexistent query"})

    # Should return a message indicating no results
    assert "No relevant information was found" in result


@patch("src.agentic_rag.tools.get_retriever_components")
def test_retriever_tool_multiple_chunks(mock_get_components):
    """Test retriever tool with multiple chunks returned."""
    mock_vector_store = Mock()
    mock_vector_store.similarity_search.return_value = [
        _document("First document content about LangGraph.", source="doc1.txt"),
        _document("Second document content about agents.", source="doc2.txt"),
    ]

    mock_get_components.return_value = {"vector_store": mock_vector_store}

    # Invoke the tool
    result = retriever_tool.invoke({"query": "LangGraph agents"})

    # Should contain both documents
    assert "Document 1" in result
    assert "Document 2" in result
    assert "First document" in result
    assert "Second document" in result
    assert "doc1.txt" in result
    assert "doc2.txt" in result


@patch("src.agentic_rag.tools.get_retriever_components")
def test_retriever_tool_filters_empty_chunks(mock_get_components):
    """Test that empty or separator chunks are filtered out."""
    mock_vector_store = Mock()
    mock_vector_store.similarity_search.return_value = [
        _document("=====", source="separator.txt"),  # Separator
        _document("   ", source="whitespace.txt"),  # Whitespace only
        _document("Actual content", source="valid.txt"),  # Valid content
    ]

    mock_get_components.return_value = {"vector_store": mock_vector_store}

    # Invoke the tool
    result = retriever_tool.invoke({"query": "test"})

    # Should only contain the valid document
    assert "Document 1" in result
    assert "Actual content" in result
    assert "valid.txt" in result
    # Should not contain "Document 2" since separators were filtered
    assert "Document 2" not in result


@patch("src.agentic_rag.tools.get_vector_store")
def test_get_retriever_components_initialization(mock_get_store):
    """Test that retriever components are properly initialized."""
    # Reset cache
    tools_module._vector_store_cache = None

    mock_store = Mock()
    mock_get_store.return_value = mock_store

    # Call function
    result = get_retriever_components()

    # Assertions
    assert result == {"vector_store": mock_store}
    mock_get_store.assert_called_once_with()


@patch("src.agentic_rag.tools.get_vector_store")
def test_get_retriever_components_caching(mock_get_store):
    """Test that retriever components are cached after first call."""
    # Set up cache with values
    mock_cached_store = Mock()
    tools_module._vector_store_cache = mock_cached_store

    # Call function
    result = get_retriever_components()

    # Should return cached values without re-initializing
    assert result["vector_store"] == mock_cached_store
    mock_get_store.assert_not_called()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
