import datetime as dt

import mongomock
import pytest

from app import MONTHLY_MEAN, SPREAD, create_app, generate_temp

TODAY = dt.date(2026, 12, 1)


@pytest.fixture
def client():
    db = mongomock.MongoClient().db
    app = create_app(db=db, today=lambda: TODAY)
    app.testing = True
    return app.test_client()


def test_forecast_format(client):
    r = client.get("/forecast?location=London&date=2026-12-05")
    assert r.status_code == 200
    body = r.json
    assert set(body) == {"status", "location", "date", "temp"}
    assert body["status"] == "success"
    assert body["location"] == "London"
    assert body["date"] == "2026-12-05"
    assert isinstance(body["temp"], int)


def test_same_location_and_date_returns_same_temp(client):
    first = client.get("/forecast?location=london&date=2026-12-05")
    second = client.get("/forecast?location=LONDON&date=2026-12-05")
    assert first.headers["X-Forecast-Source"] == "generated"
    assert second.headers["X-Forecast-Source"] == "stored"
    assert first.json["temp"] == second.json["temp"]


def test_location_by_id_or_name_share_the_stored_value(client):
    by_name = client.get("/forecast?location=Dundee&date=2027-01-10").json["temp"]
    by_id = client.get("/forecast/dundee/2027-01-10").json["temp"]
    assert by_name == by_id


def test_today_is_allowed(client):
    assert client.get("/forecast?location=London&date=2026-12-01").status_code == 200


def test_past_date_rejected(client):
    r = client.get("/forecast?location=London&date=2026-11-30")
    assert r.status_code == 400
    assert r.json["status"] == "error"


def test_unknown_location_rejected(client):
    r = client.get("/forecast?location=Atlantis&date=2026-12-05")
    assert r.status_code == 404


@pytest.mark.parametrize("bad", ["2026-13-01", "05-12-2026", "tomorrow", ""])
def test_bad_date_format_rejected(client, bad):
    assert client.get(f"/forecast?location=London&date={bad}").status_code == 400


def test_generated_temp_is_within_seasonal_range():
    for month in range(1, 13):
        temp = generate_temp(dt.date(2027, month, 15))
        mean = MONTHLY_MEAN[month - 1]
        assert mean - SPREAD <= temp <= mean + SPREAD
