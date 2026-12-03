"""Tests for the vector-store seeding logic in data/load_documents.py."""

import os
import sys
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from data.load_documents import seed_vector_store

SAMPLE = Path(__file__).resolve().parent.parent / "data" / "sample_knowledge.txt"


def _store_with_hits(hits: list) -> Mock:
    store = Mock()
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
def test_seed_treats_probe_failure_as_empty(mock_get_store) -> None:
    """A missing collection or unreachable backend must not block seeding."""
    store = Mock()
    store.similarity_search.side_effect = RuntimeError("collection does not exist")
    store.add_texts.return_value = ["id1"]
    mock_get_store.return_value = store

    inserted = seed_vector_store(docs_to_load=str(SAMPLE))

    assert inserted > 0


@patch("data.load_documents.get_vector_store")
def test_seed_replace_recreates_collection(mock_get_store) -> None:
    store = _store_with_hits([Mock()])
    store.add_texts.return_value = ["id1"]
    fresh_store = Mock()
    fresh_store.similarity_search.return_value = []
    fresh_store.add_texts.return_value = ["id1"]
    mock_get_store.side_effect = [store, fresh_store]

    inserted = seed_vector_store(docs_to_load=str(SAMPLE), replace=True)

    store.delete_collection.assert_called_once()
    assert inserted > 0
    fresh_store.add_texts.assert_called_once()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
