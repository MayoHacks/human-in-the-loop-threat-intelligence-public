import pytest

from app.config import get_database_url, get_repository_backend


def test_get_repository_backend_defaults_to_memory_when_unset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("REPOSITORY_BACKEND", raising=False)

    assert get_repository_backend() == "memory"


def test_get_repository_backend_returns_memory_when_set_explicitly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("REPOSITORY_BACKEND", "memory")

    assert get_repository_backend() == "memory"


def test_get_repository_backend_returns_postgres_when_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("REPOSITORY_BACKEND", "postgres")

    assert get_repository_backend() == "postgres"


def test_get_repository_backend_raises_for_invalid_value(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("REPOSITORY_BACKEND", "mysql")

    with pytest.raises(RuntimeError, match="mysql"):
        get_repository_backend()


def test_get_database_url_raises_when_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)

    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        get_database_url()


def test_get_database_url_raises_for_non_asyncpg_scheme(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@host/db")

    with pytest.raises(RuntimeError, match="postgresql\\+asyncpg://"):
        get_database_url()


def test_get_database_url_returns_valid_url_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    url = "postgresql+asyncpg://user:pass@host/db"
    monkeypatch.setenv("DATABASE_URL", url)

    assert get_database_url() == url
