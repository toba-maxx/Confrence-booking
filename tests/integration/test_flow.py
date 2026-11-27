"""End-to-end checks against running services (Docker Compose locally, or the
live Azure URLs in the pipeline's smoke stage)."""

import datetime as dt
import os
import time
import uuid

import pytest
import requests

AUTH = os.environ.get("AUTH_URL", "http://localhost:8001")
WEATHER = os.environ.get("WEATHER_URL", "http://localhost:8002")
LOCATIONS = os.environ.get("LOCATION_URL", "http://localhost:8003")
BOOKING = os.environ.get("BOOKING_URL", "http://localhost:8004")
FRONTEND = os.environ.get("FRONTEND_URL", "http://localhost:8080")


def wait_for(url, seconds=90):
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            if requests.get(url, timeout=3).status_code == 200:
                return
        except requests.RequestException:
            pass
        time.sleep(2)
    pytest.fail(f"{url} did not become healthy")


@pytest.fixture(scope="session", autouse=True)
def services_up():
    for base in (AUTH, WEATHER, LOCATIONS, BOOKING, FRONTEND):
        wait_for(f"{base}/health")


def future(days):
    return (dt.date.today() + dt.timedelta(days=days)).isoformat()


def test_weather_is_stored_after_first_call():
    date = future(30 + uuid.uuid4().int % 300)
    first = requests.get(
        f"{WEATHER}/forecast", params={"location": "Edinburgh", "date": date}
    ).json()
    second = requests.get(
        f"{WEATHER}/forecast", params={"location": "Edinburgh", "date": date}
    ).json()
    assert first["status"] == "success"
    assert first["temp"] == second["temp"]


def test_full_booking_journey():
    email = f"it-{uuid.uuid4().hex[:8]}@example.com"
    r = requests.post(
        f"{AUTH}/register", json={"name": "IT User", "email": email, "password": "password123"}
    )
    assert r.status_code == 201
    headers = {"Authorization": f"Bearer {r.json()['token']}"}

    rooms = requests.get(f"{LOCATIONS}/rooms", params={"location": "dundee"}).json()["rooms"]
    assert rooms

    # find a free room/date pair (other runs may have booked some)
    for offset in range(5, 400):
        date = future(offset)
        booked = requests.get(f"{BOOKING}/availability", params={"date": date}).json()[
            "booked_room_ids"
        ]
        free = [room for room in rooms if room["id"] not in booked]
        if free:
            room = free[0]
            break

    r = requests.post(
        f"{BOOKING}/bookings", json={"room_id": room["id"], "date": date}, headers=headers
    )
    assert r.status_code == 201, r.text
    booking = r.json()["booking"]

    temp = requests.get(f"{WEATHER}/forecast", params={"location": "dundee", "date": date}).json()[
        "temp"
    ]
    assert booking["temp"] == temp  # booking used the stored forecast

    again = requests.post(
        f"{BOOKING}/bookings", json={"room_id": room["id"], "date": date}, headers=headers
    )
    assert again.status_code == 409  # no double booking

    mine = requests.get(f"{BOOKING}/bookings/me", headers=headers).json()["bookings"]
    assert [b["id"] for b in mine] == [booking["id"]]


def test_frontend_home_page():
    r = requests.get(FRONTEND)
    assert r.status_code == 200 and "Book a conference room" in r.text
