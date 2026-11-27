import datetime as dt

import jwt
import mongomock
import pytest

from app import create_app

TODAY = dt.date(2026, 12, 1)
USER = {"sub": "u1", "email": "user@example.com", "name": "Test User", "role": "user"}
OTHER = {"sub": "u2", "email": "other@example.com", "name": "Other", "role": "user"}
ADMIN = {"sub": "a1", "email": "admin@example.com", "name": "Admin", "role": "admin"}
ROOMS = {
    "lon-pod": {
        "id": "lon-pod",
        "name": "Pod 3",
        "capacity": 6,
        "base_price": 50,
        "location_id": "london",
        "location_name": "London",
    },
}


def auth(claims):
    return {
        "Authorization": "Bearer "
        + jwt.encode(claims, "dev-only-jwt-secret-change-me-in-production", algorithm="HS256")
    }


class FakeServices:
    def __init__(self, temp=24):
        self.temp = temp
        self.weather_calls = []

    def get_room(self, room_id):
        return ROOMS.get(room_id)

    def get_temp(self, location_id, date):
        self.weather_calls.append((location_id, date))
        return self.temp


class FakeQueue:
    def __init__(self):
        self.sent = []

    def send(self, message):
        self.sent.append(message)
        return True


@pytest.fixture
def ctx():
    services, queue = FakeServices(), FakeQueue()
    app = create_app(
        db=mongomock.MongoClient().db, services=services, queue=queue, today=lambda: TODAY
    )
    app.testing = True
    return app.test_client(), services, queue


def book(client, claims=USER, **body):
    body = {"room_id": "lon-pod", "date": "2026-12-10", **body}
    return client.post("/bookings", json=body, headers=auth(claims))


def test_booking_requires_login(ctx):
    client, _, _ = ctx
    assert (
        client.post("/bookings", json={"room_id": "lon-pod", "date": "2026-12-10"}).status_code
        == 401
    )


def test_booking_uses_weather_and_stores_final_price(ctx):
    client, services, queue = ctx
    r = book(client)
    assert r.status_code == 201
    b = r.json["booking"]
    assert services.weather_calls == [("london", "2026-12-10")]
    assert (b["temp"], b["surcharge_pct"], b["final_price"]) == (24, 10, 55.0)
    assert queue.sent[0]["booking_id"] == b["id"]


def test_room_cannot_be_double_booked(ctx):
    client, _, _ = ctx
    assert book(client).status_code == 201
    assert book(client, claims=OTHER).status_code == 409


def test_past_date_and_unknown_room_rejected(ctx):
    client, _, _ = ctx
    assert book(client, date="2026-11-30").status_code == 400
    assert book(client, room_id="nope").status_code == 404


def test_attendees_over_capacity_rejected(ctx):
    client, _, _ = ctx
    assert book(client, attendees=7).status_code == 400
    assert book(client, attendees=6).status_code == 201


def test_quote_and_availability(ctx):
    client, _, _ = ctx
    q = client.get("/quote?room_id=lon-pod&date=2026-12-10").json["quote"]
    assert q["final_price"] == 55.0 and q["available"] is True
    book(client)
    assert client.get("/quote?room_id=lon-pod&date=2026-12-10").json["quote"]["available"] is False
    avail = client.get("/availability?date=2026-12-10&location=london").json
    assert avail["booked_room_ids"] == ["lon-pod"]


def test_users_see_own_bookings_and_admin_sees_all(ctx):
    client, _, _ = ctx
    book(client)
    book(client, claims=OTHER, date="2026-12-11")
    mine = client.get("/bookings/me", headers=auth(USER)).json["bookings"]
    assert [b["date"] for b in mine] == ["2026-12-10"]
    assert client.get("/bookings", headers=auth(USER)).status_code == 403
    assert len(client.get("/bookings", headers=auth(ADMIN)).json["bookings"]) == 2


def test_weather_failure_returns_502():
    class Broken(FakeServices):
        def get_temp(self, location_id, date):
            raise ValueError("down")

    app = create_app(
        db=mongomock.MongoClient().db, services=Broken(), queue=FakeQueue(), today=lambda: TODAY
    )
    r = app.test_client().post(
        "/bookings", json={"room_id": "lon-pod", "date": "2026-12-10"}, headers=auth(USER)
    )
    assert r.status_code == 502
