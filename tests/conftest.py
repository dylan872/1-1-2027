import pytest

from app import store


@pytest.fixture(autouse=True)
def empty_database(monkeypatch, tmp_path):
    """Every test gets its own database, never the real one."""
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "test.db")
