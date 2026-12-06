"""Test setup.

By default tests run on in-memory SQLite (fast, zero setup). Set TEST_DATABASE_URL to a
PostgreSQL URL to run the same suite on Postgres (CI does this) - this also enables the
concurrency test, which relies on real row-level locking (SELECT ... FOR UPDATE).
"""
import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.security import hash_password
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models import Role, User

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL", "sqlite://")
IS_POSTGRES = TEST_DATABASE_URL.startswith("postgresql")


@pytest.fixture()
def engine():
    if IS_POSTGRES:
        eng = create_engine(TEST_DATABASE_URL, pool_size=20)
    else:
        eng = create_engine(
            TEST_DATABASE_URL, connect_args={"check_same_thread": False}, poolclass=StaticPool
        )
    Base.metadata.drop_all(eng)
    Base.metadata.create_all(eng)
    yield eng
    Base.metadata.drop_all(eng)
    eng.dispose()


@pytest.fixture()
def session_factory(engine):
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@pytest.fixture()
def client(session_factory, monkeypatch):
    def override_get_db():
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr("app.main.SessionLocal", session_factory)
    yield TestClient(app)
    app.dependency_overrides.clear()


def _make_user(session_factory, email: str, role: Role) -> None:
    with session_factory() as db:
        db.add(
            User(
                email=email,
                full_name=email.split("@")[0].title(),
                hashed_password=hash_password("password123"),
                role=role,
            )
        )
        db.commit()


def _login(client: TestClient, email: str) -> dict[str, str]:
    r = client.post("/auth/login", data={"username": email, "password": "password123"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture()
def admin_h(client, session_factory):
    _make_user(session_factory, "admin@example.com", Role.admin)
    return _login(client, "admin@example.com")


@pytest.fixture()
def manager_h(client, session_factory):
    _make_user(session_factory, "manager@example.com", Role.manager)
    return _login(client, "manager@example.com")


@pytest.fixture()
def cashier_h(client, session_factory):
    _make_user(session_factory, "cashier@example.com", Role.cashier)
    return _login(client, "cashier@example.com")


@pytest.fixture()
def make_product(client, manager_h):
    def _make(sku="SKU-1", price="10.00", stock=10, name=None, **extra):
        r = client.post(
            "/products",
            json={"sku": sku, "name": name or f"Product {sku}", "price": price,
                  "stock_quantity": stock, **extra},
            headers=manager_h,
        )
        assert r.status_code == 201, r.text
        return r.json()

    return _make
