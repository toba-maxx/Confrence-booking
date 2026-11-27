import jwt
import mongomock
import pytest

from app import create_app

SECRET = "test-secret-that-is-long-enough-for-hs256"


@pytest.fixture
def client():
    db = mongomock.MongoClient().db
    app = create_app(db=db, secret=SECRET)
    app.testing = True
    return app.test_client()


def test_health(client):
    assert client.get("/health").json["status"] == "ok"


def test_register_returns_token_with_user_role(client):
    r = client.post(
        "/register", json={"name": "Ada", "email": "Ada@Test.com", "password": "secret123"}
    )
    assert r.status_code == 201
    claims = jwt.decode(r.json["token"], SECRET, algorithms=["HS256"])
    assert claims["email"] == "ada@test.com"
    assert claims["role"] == "user"


def test_register_rejects_short_password(client):
    r = client.post("/register", json={"name": "Ada", "email": "a@test.com", "password": "short"})
    assert r.status_code == 400


def test_register_rejects_duplicate_email(client):
    body = {"name": "Ada", "email": "a@test.com", "password": "secret123"}
    client.post("/register", json=body)
    assert client.post("/register", json=body).status_code == 409


def test_seeded_admin_can_log_in(client):
    r = client.post("/login", json={"email": "admin@example.com", "password": "Admin123!"})
    assert r.status_code == 200
    assert jwt.decode(r.json["token"], SECRET, algorithms=["HS256"])["role"] == "admin"


def test_login_wrong_password(client):
    r = client.post("/login", json={"email": "admin@example.com", "password": "nope"})
    assert r.status_code == 401


def test_me_with_and_without_token(client):
    token = client.post("/login", json={"email": "user@example.com", "password": "User123!"}).json[
        "token"
    ]
    r = client.get("/me", headers={"Authorization": f"Bearer {token}"})
    assert r.json["user"]["email"] == "user@example.com"
    assert client.get("/me").status_code == 401


def test_password_is_stored_hashed():
    db = mongomock.MongoClient().db
    app = create_app(db=db, secret=SECRET)
    app.test_client().post(
        "/register", json={"name": "Ada", "email": "h@test.com", "password": "secret123"}
    )
    stored = db.users.find_one({"email": "h@test.com"})
    assert "password" not in stored
    assert stored["password_hash"].startswith("$2")
