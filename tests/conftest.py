"""Fixtures compartidas. Sin MongoDB real: mongomock en memoria."""

from __future__ import annotations

import mongomock
import pytest

from bind_manager import create_app
from bind_manager.config import Config, load_config

ADMIN_PASSWORD = "AdminPassDePrueba!"
ALLOWED_IP = "127.0.0.1"
OUTSIDE_IP = "10.0.0.5"

BASE_ENV = {
    "APP_BIND_HOST": "0.0.0.0",
    "APP_PORT": "8080",
    "APP_ADMIN_PASS": ADMIN_PASSWORD,
    "APP_SECRET_KEY": "x" * 48,
    "LOCAL_NET": "127.0.0.0/8",
    "TRUSTED_PROXIES": "",
    "MONGO_USER": "bindmanager",
    "MONGO_PASS": "p@ss:word",
    "MONGO_HOST": "mongo",
    "MONGO_DB": "bind_manager_test",
}


@pytest.fixture
def config() -> Config:
    return load_config(BASE_ENV)


@pytest.fixture
def db():
    return mongomock.MongoClient().bind_manager_test


@pytest.fixture
def app(config, db):
    application = create_app(config=config, db=db)
    application.config.update(TESTING=True, WTF_CSRF_ENABLED=False)
    return application


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def login(client):
    def _login(password: str = ADMIN_PASSWORD, ip: str = ALLOWED_IP, username: str = "admin"):
        return client.post(
            "/login",
            data={"username": username, "password": password},
            environ_base={"REMOTE_ADDR": ip},
            follow_redirects=False,
        )

    return _login
