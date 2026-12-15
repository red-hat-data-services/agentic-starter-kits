"""Regression checks for PostgreSQL connection settings."""

import pytest
from sqlalchemy.engine import make_url
from src.agentic_rag.vector_store import _pgvector_connection


def test_postgres_credentials_round_trip(monkeypatch):
    settings = {
        "POSTGRES_HOST": "postgres.internal",
        "POSTGRES_PORT": "5432",
        "POSTGRES_DB": "agent_memory",
        "POSTGRES_USER": "agent@team",
        "POSTGRES_PASSWORD": "test@password:/?#%",
    }
    for name, value in settings.items():
        monkeypatch.setenv(name, value)

    url = make_url(_pgvector_connection())
    assert url.host == settings["POSTGRES_HOST"]
    assert url.username == settings["POSTGRES_USER"]
    assert url.password == settings["POSTGRES_PASSWORD"]
    assert url.database == settings["POSTGRES_DB"]


def test_postgres_requires_password(monkeypatch):
    monkeypatch.setenv("POSTGRES_HOST", "postgres.internal")
    monkeypatch.setenv("POSTGRES_USER", "agent")
    monkeypatch.setenv("POSTGRES_DB", "agent_memory")
    monkeypatch.delenv("POSTGRES_PASSWORD", raising=False)

    with pytest.raises(ValueError, match="POSTGRES_PASSWORD"):
        _pgvector_connection()
