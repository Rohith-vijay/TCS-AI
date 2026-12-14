import fakeredis
import pytest

from app import create_app
from app.config import TestConfig
from app.extensions import db as _db


@pytest.fixture
def app():
    app = create_app(TestConfig)
    app.extensions["redis"] = fakeredis.FakeRedis()
    with app.app_context():
        yield app


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def db(app):
    _db.create_all()
    yield _db
    _db.session.remove()
    with _db.engine.begin() as conn:  # self-referencing rows (categories) block FK-checked drops
        conn.exec_driver_sql("PRAGMA foreign_keys=OFF")
    _db.drop_all()
