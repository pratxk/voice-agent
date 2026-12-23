import pytest

from core import config, db


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    """Every test gets its own freshly seeded SQLite file."""
    path = tmp_path / "mock.db"
    monkeypatch.setattr(config, "DB_PATH", path)
    db.seed(path)
    return path
