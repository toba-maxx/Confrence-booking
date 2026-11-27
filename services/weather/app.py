"""Weather Forecast Service: stand-alone REST API.

Returns a random integer temperature for a known location and a current or
future date. The first value generated for a location and date is stored, so
every later request returns the same temperature.
"""

import datetime as dt
import json
import os
import random
import re

from flask import Flask, jsonify, request
from pymongo import MongoClient, errors

HERE = os.path.dirname(os.path.abspath(__file__))
SEED_FILE = os.environ.get("SEED_FILE") or next(
    p
    for p in (
        os.path.join(HERE, "seed", "locations.json"),
        os.path.join(HERE, "..", "..", "seed", "locations.json"),
    )
    if os.path.exists(p)
)

# Rough UK daily mean temperature for each month (Jan..Dec), in degrees C.
MONTHLY_MEAN = [5, 5, 7, 9, 12, 15, 17, 17, 14, 11, 7, 5]
SPREAD = 6


def get_db():
    client = MongoClient(os.environ.get("MONGO_URI", "mongodb://localhost:27017"))
    return client[os.environ.get("DB_NAME", "weather_db")]


def seed_locations(db, path=SEED_FILE):
    with open(path) as f:
        for loc in json.load(f):
            try:
                db.locations.update_one(
                    {"_id": loc["_id"]}, {"$set": {"name": loc["name"]}}, upsert=True
                )
            except errors.DuplicateKeyError:
                pass  # another worker seeded it first


def generate_temp(date, rng=random):
    mean = MONTHLY_MEAN[date.month - 1]
    return rng.randint(mean - SPREAD, mean + SPREAD)


def parse_date(value):
    if not value or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return None
    try:
        return dt.date.fromisoformat(value)
    except ValueError:
        return None


def error(message, code):
    return jsonify(status="error", message=message), code


def create_app(db=None, today=None):
    app = Flask(__name__)
    app.json.sort_keys = False  # keep the field order from the brief's example
    db = db if db is not None else get_db()
    db.forecasts.create_index([("location_id", 1), ("date", 1)], unique=True)
    seed_locations(db)
    get_today = today or (lambda: dt.datetime.now(dt.timezone.utc).date())

    def find_location(value):
        value = (value or "").strip()
        if not value:
            return None
        loc = db.locations.find_one({"_id": value.lower()})
        if loc:
            return loc
        pattern = "^" + re.escape(value) + "$"
        return db.locations.find_one({"name": {"$regex": pattern, "$options": "i"}})

    @app.get("/health")
    def health():
        return jsonify(status="ok", service="weather", version=os.environ.get("APP_VERSION", "dev"))

    @app.get("/locations")
    def locations():
        return jsonify(
            status="success",
            locations=[{"id": loc["_id"], "name": loc["name"]} for loc in db.locations.find()],
        )

    @app.get("/forecast")
    def forecast():
        return get_forecast(request.args.get("location"), request.args.get("date"))

    @app.get("/forecast/<location>/<date>")
    def forecast_path(location, date):
        return get_forecast(location, date)

    def get_forecast(location_value, date_value):
        loc = find_location(location_value)
        if not loc:
            return error("Unknown location", 404)
        date = parse_date(date_value)
        if not date:
            return error("Date must be in YYYY-MM-DD format", 400)
        if date < get_today():
            return error("Date must be today or in the future", 400)

        key = {"location_id": loc["_id"], "date": date.isoformat()}
        source = "stored"
        doc = db.forecasts.find_one(key)
        if not doc:
            doc = {**key, "temp": generate_temp(date)}
            try:
                db.forecasts.insert_one(doc)
                source = "generated"
            except errors.DuplicateKeyError:
                # Another request stored it first: use that value.
                doc = db.forecasts.find_one(key)

        response = jsonify(
            status="success", location=loc["name"], date=key["date"], temp=int(doc["temp"])
        )
        response.headers["X-Forecast-Source"] = source
        return response

    return app


if __name__ == "__main__":
    create_app().run(host="0.0.0.0", port=int(os.environ.get("PORT", 8000)))
