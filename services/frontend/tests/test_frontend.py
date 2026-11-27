import pytest

from app import create_app


class FakeApi:
    def __init__(self):
        self.calls = []

    def call(self, service, method, path, token=None, **kwargs):
        self.calls.append((service, method, path, token))
        if path == "/locations":
            return 200, {"locations": [{"id": "london", "name": "London"}]}
        if path == "/rooms":
            return 200, {"rooms": [{"id": "lon-pod", "name": "Pod 3"}]}
        if path == "/availability":
            return 200, {"booked_room_ids": []}
        if path == "/quote":
            return 200, {
                "quote": {
                    "room_id": "lon-pod",
                    "room_name": "Pod 3",
                    "location_id": "london",
                    "location_name": "London",
                    "capacity": 6,
                    "date": "2026-12-10",
                    "temp": 24,
                    "base_price": 50,
                    "surcharge_pct": 10,
                    "final_price": 55.0,
                }
            }
        if path == "/login":
            ok = kwargs["json"]["password"] == "User123!"
            return (
                (200, {"token": "tok"}) if ok else (401, {"message": "Invalid email or password"})
            )
        if path == "/me":
            return 200, {
                "user": {
                    "sub": "u1",
                    "email": "user@example.com",
                    "name": "Test User",
                    "role": "user",
                }
            }
        if path == "/bookings" and method == "POST":
            return 201, {
                "booking": {
                    "room_name": "Pod 3",
                    "location_name": "London",
                    "date": "2026-12-10",
                    "final_price": 55.0,
                }
            }
        if path == "/bookings/me":
            return 200, {"bookings": []}
        return 404, {"message": "not found"}


@pytest.fixture
def ctx():
    api = FakeApi()
    app = create_app(api=api)
    app.testing = True
    return app.test_client(), api


def login(client):
    return client.post("/login", data={"email": "user@example.com", "password": "User123!"})


def test_home_page_lists_locations(ctx):
    client, _ = ctx
    page = client.get("/").get_data(as_text=True)
    assert "London" in page and "Book a conference room" in page


def test_search_shows_price_and_forecast(ctx):
    client, _ = ctx
    page = client.get("/?location=london&date=2026-12-10").get_data(as_text=True)
    assert "£55.00" in page and "24°C" in page


def test_booking_needs_login(ctx):
    client, _ = ctx
    r = client.post("/book", data={"room_id": "lon-pod", "date": "2026-12-10"})
    assert r.status_code == 302 and "/login" in r.headers["Location"]


def test_login_then_book_sends_token(ctx):
    client, api = ctx
    assert login(client).status_code == 302
    r = client.post(
        "/book", data={"room_id": "lon-pod", "date": "2026-12-10"}, follow_redirects=True
    )
    assert "Booked Pod 3" in r.get_data(as_text=True)
    assert ("booking", "POST", "/bookings", "tok") in api.calls


def test_wrong_password_shows_error(ctx):
    client, _ = ctx
    r = client.post("/login", data={"email": "user@example.com", "password": "bad"})
    assert "Invalid email or password" in r.get_data(as_text=True)


def test_admin_page_blocked_for_normal_user(ctx):
    client, _ = ctx
    login(client)
    r = client.get("/admin/bookings")
    assert r.status_code == 302


def test_weather_page_is_admin_only(ctx):
    client, _ = ctx
    assert "/login" in client.get("/forecast").headers["Location"]
    login(client)
    r = client.get("/forecast")
    assert r.status_code == 302 and r.headers["Location"].endswith("/")
    assert "Weather API" not in client.get("/").get_data(as_text=True)
