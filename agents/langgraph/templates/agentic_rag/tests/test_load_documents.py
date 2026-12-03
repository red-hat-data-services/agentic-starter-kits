"""Tests for the vector-store seeding logic in data/load_documents.py."""

import os
import sys
from pathlib import Path
from unittest.mock import Mock, call, patch

import pytest
from langchain_core.vectorstores import VectorStore

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from data.load_documents import seed_vector_store

SAMPLE = Path(__file__).resolve().parent.parent / "data" / "sample_knowledge.txt"


def _store_with_hits(hits: list) -> Mock:
    store = Mock(spec=VectorStore)
    store.similarity_search.return_value = hits
    return store


@patch("data.load_documents.get_vector_store")
def test_seed_skips_when_collection_already_has_documents(mock_get_store) -> None:
    """A non-empty collection must not be re-seeded.

    Regression test: the emptiness check originally called VectorStore.get(),
    which neither PGVector nor Milvus implements — the AttributeError was
    swallowed as "empty" and every startup re-seeded, duplicating all chunks.
    """
    store = _store_with_hits([Mock()])
    mock_get_store.return_value = store

    inserted = seed_vector_store(docs_to_load=str(SAMPLE))

    assert inserted == 0
    store.add_texts.assert_not_called()
    store.similarity_search.assert_called_once()


@patch("data.load_documents.get_vector_store")
def test_seed_inserts_when_collection_empty(mock_get_store) -> None:
    store = _store_with_hits([])
    store.add_texts.return_value = ["id1", "id2"]
    mock_get_store.return_value = store

    inserted = seed_vector_store(docs_to_load=str(SAMPLE))

    assert inserted > 0
    store.add_texts.assert_called_once()


@patch("data.load_documents.get_vector_store")
def test_seed_probe_failure_does_not_insert_documents(mock_get_store) -> None:
    """An unavailable embeddings endpoint must not trigger duplicate inserts."""
    store = Mock(spec=VectorStore)
    store.similarity_search.side_effect = TimeoutError("embeddings unavailable")
    mock_get_store.return_value = store

    with pytest.raises(TimeoutError, match="embeddings unavailable"):
        seed_vector_store(docs_to_load=str(SAMPLE))

    store.add_texts.assert_not_called()


@patch("data.load_documents.get_vector_store")
def test_seed_replace_recreates_collection(mock_get_store) -> None:
    store = _store_with_hits([Mock()])
    store.add_texts.return_value = ["id1"]
    fresh_store = Mock(spec=VectorStore)
    fresh_store.add_texts.return_value = ["id1"]
    mock_get_store.side_effect = [store, fresh_store]

    inserted = seed_vector_store(docs_to_load=str(SAMPLE), replace=True)

    mock_get_store.assert_has_calls([call(), call(drop_old=True)])
    store.add_texts.assert_not_called()
    assert inserted > 0
    fresh_store.add_texts.assert_called_once()


@patch("data.load_documents.get_vector_store")
def test_seed_replace_failure_does_not_append(mock_get_store) -> None:
    store = _store_with_hits([Mock()])
    mock_get_store.side_effect = [store, RuntimeError("reset failed")]

    with pytest.raises(RuntimeError, match="reset failed"):
        seed_vector_store(docs_to_load=str(SAMPLE), replace=True)

    store.add_texts.assert_not_called()


def test_milvus_seed_skip_and_replace(tmp_path, monkeypatch) -> None:
    """Exercise the pinned backend, including its actual collection reset API."""
    from langchain_core.embeddings import DeterministicFakeEmbedding
    from src.agentic_rag.vector_store import get_vector_store

    monkeypatch.setenv("VECTOR_STORE_PROVIDER", "milvus")
    monkeypatch.setenv("VECTOR_STORE_PATH", str(tmp_path / "knowledge.db"))
    monkeypatch.setenv("VECTOR_STORE_COLLECTION", "seed_test")
    monkeypatch.setattr(
        "src.agentic_rag.vector_store.get_embeddings",
        lambda: DeterministicFakeEmbedding(size=8),
    )
    docs = tmp_path / "knowledge.txt"
    docs.write_text("Original knowledge.")
    store = get_vector_store()
    try:
        assert seed_vector_store(str(docs)) == 1
        assert seed_vector_store(str(docs)) == 0

        # Invalid input must not erase the existing collection.
        with pytest.raises(RuntimeError):
            seed_vector_store(str(tmp_path / "missing.txt"), replace=True)
        assert seed_vector_store(str(docs)) == 0

        docs.write_text("Replacement knowledge.")
        assert seed_vector_store(str(docs), replace=True) == 1
        results = get_vector_store().similarity_search("knowledge", k=10)
        assert [doc.page_content for doc in results] == ["Replacement knowledge."]
    finally:
        store.client.close()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
