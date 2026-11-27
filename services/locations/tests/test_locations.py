import jwt
import mongomock
import pytest

from app import create_app

ADMIN = {"sub": "1", "email": "admin@example.com", "name": "Admin", "role": "admin"}
USER = {"sub": "2", "email": "user@example.com", "name": "User", "role": "user"}


def auth(claims):
    return {
        "Authorization": "Bearer "
        + jwt.encode(claims, "dev-only-jwt-secret-change-me-in-production", algorithm="HS256")
    }


@pytest.fixture
def client():
    app = create_app(db=mongomock.MongoClient().db)
    app.testing = True
    return app.test_client()


def test_seed_data_loaded(client):
    locs = client.get("/locations").json["locations"]
    assert len(locs) == 5
    assert {"London", "Dundee"} <= {loc["name"] for loc in locs}


def test_every_room_has_capacity_and_base_price(client):
    rooms = client.get("/rooms").json["rooms"]
    assert len(rooms) >= 10
    assert all(r["capacity"] > 0 and r["base_price"] > 0 for r in rooms)


def test_filter_rooms_by_location_and_capacity(client):
    rooms = client.get("/rooms?location=london&min_capacity=20").json["rooms"]
    assert {r["id"] for r in rooms} == {"lon-thames", "lon-shard"}


def test_get_room_includes_location_name(client):
    room = client.get("/rooms/dun-tay").json["room"]
    assert room["location_name"] == "Dundee"
    assert client.get("/rooms/nope").status_code == 404


def test_add_room_needs_admin(client):
    body = {"location_id": "london", "name": "New Room", "capacity": 10, "base_price": 70}
    assert client.post("/rooms", json=body).status_code == 401
    assert client.post("/rooms", json=body, headers=auth(USER)).status_code == 403
    r = client.post("/rooms", json=body, headers=auth(ADMIN))
    assert r.status_code == 201
    assert r.json["room"]["id"] == "lon-new-room"


def test_add_room_validates_numbers(client):
    body = {"location_id": "london", "name": "Bad", "capacity": 0, "base_price": 70}
    assert client.post("/rooms", json=body, headers=auth(ADMIN)).status_code == 400


def test_update_and_delete_room(client):
    r = client.put("/rooms/dun-tay", json={"base_price": 55}, headers=auth(ADMIN))
    assert r.json["room"]["base_price"] == 55
    assert client.delete("/rooms/dun-tay", headers=auth(ADMIN)).status_code == 200
    assert client.get("/rooms/dun-tay").status_code == 404


def test_add_location(client):
    r = client.post("/locations", json={"name": "Glasgow"}, headers=auth(ADMIN))
    assert r.status_code == 201
    assert client.get("/locations/glasgow").json["location"]["name"] == "Glasgow"
