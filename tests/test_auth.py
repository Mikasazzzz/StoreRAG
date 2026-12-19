"""KnowFlow 身份认证集成测试。"""

import pytest

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from types import SimpleNamespace

from app.core.config import get_settings
from app.db.base import Base
from app.db.session import get_db
from app.models.identity import (
    User,
    Organization,
    Membership,
)
from app.api.auth import router as auth_router
from app.security.auth import hash_password


@pytest.fixture
def client():
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    Base.metadata.create_all(engine)

    Factory = sessionmaker(
        bind=engine,
        expire_on_commit=False,
    )

    with Factory() as db:
        db.add_all([
            Organization(
                id="o" * 32,
                slug="demo-team",
                name="Demo Team",
            ),
            User(
                id="a" * 32,
                email="admin@example.com",
                password_hash=hash_password(
                    "AdminPassword123!"
                ),
            ),
            Membership(
                user_id="a" * 32,
                organization_id="o" * 32,
                role="admin",
            ),
        ])
        db.commit()

    settings = SimpleNamespace(
        JWT_SECRET_KEY="test-secret-" * 6,
        JWT_ISSUER="knowflow",
        JWT_AUDIENCE="knowflow-api",
        JWT_ACCESS_MINUTES=30,
    )

    def override_db():
        with Factory() as db:
            yield db

    app = FastAPI()
    app.include_router(auth_router)
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_settings] = (
        lambda: settings
    )

    with TestClient(app) as test_client:
        yield test_client, Factory

    engine.dispose()


def login_admin(client):
    response = client.post(
        "/api/v1/auth/login",
        json={
            "email": "admin@example.com",
            "password": "AdminPassword123!",
            "organization_slug": "demo-team",
        },
    )

    assert response.status_code == 200

    return {
        "Authorization": (
            "Bearer " + response.json()["access_token"]
        )
    }


def test_login_and_get_current_user(client):
    api, _ = client

    headers = login_admin(api)

    response = api.get(
        "/api/v1/auth/me",
        headers=headers,
    )

    assert response.status_code == 200
    assert response.json()["role"] == "admin"


def test_invalid_password_rejected(client):
    api, _ = client

    response = api.post(
        "/api/v1/auth/login",
        json={
            "email": "admin@example.com",
            "password": "wrong-password",
            "organization_slug": "demo-team",
        },
    )

    assert response.status_code == 401


def test_admin_can_create_viewer(client):
    api, _ = client

    headers = login_admin(api)

    response = api.post(
        "/api/v1/auth/users",
        headers=headers,
        json={
            "email": "viewer@example.com",
            "password": "ViewerPassword123!",
            "role": "viewer",
        },
    )

    assert response.status_code == 201
    assert response.json()["role"] == "viewer"


def test_admin_lists_organization_members(client):
    api, _ = client
    headers = login_admin(api)

    created = api.post(
        "/api/v1/auth/users",
        headers=headers,
        json={
            "email": "member@example.com",
            "password": "MemberPassword123!",
            "role": "editor",
        },
    )
    assert created.status_code == 201

    response = api.get(
        "/api/v1/auth/users",
        headers=headers,
    )

    assert response.status_code == 200
    members = {item["email"]: item for item in response.json()}
    assert members["admin@example.com"]["role"] == "admin"
    assert members["member@example.com"]["role"] == "editor"
    assert members["member@example.com"]["is_active"] is True


def test_disabled_user_token_rejected(client):
    api, Factory = client

    headers = login_admin(api)

    with Factory() as db:
        user = db.get(User, "a" * 32)
        user.is_active = False
        db.commit()

    response = api.get(
        "/api/v1/auth/me",
        headers=headers,
    )

    assert response.status_code == 401