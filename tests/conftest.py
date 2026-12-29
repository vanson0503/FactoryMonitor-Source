import pytest
from fastapi.testclient import TestClient
from server.app import create_app
from server.config import Settings


@pytest.fixture
def app(tmp_path):
    settings = Settings(_env_file=None, database_url=f"sqlite:///{tmp_path / 'test.db'}",
                        data_dir=tmp_path / "storage", enrollment_token="enrollment-test",
                        cookie_secure=False, max_file_bytes=8 * 1024 * 1024)
    app = create_app(settings, create_tables=True)
    yield app
    app.state.engine.dispose()


@pytest.fixture
def api(app):
    with TestClient(app) as client:
        yield client


@pytest.fixture
def admin(api):
    return {}
