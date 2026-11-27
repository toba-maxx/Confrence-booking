"""Room Booking Service.

Checks the user is logged in and the room is free, asks the Weather Service
for the forecast, works out the final price, saves the booking and puts a
confirmation message on the queue.
"""

import datetime as dt
import json
import logging
import os
import re

import requests
from flask import Flask, g, jsonify, request
from pymongo import MongoClient, errors

from auth_utils import require_auth
from pricing import final_price

log = logging.getLogger("booking")
logging.basicConfig(level=logging.INFO)

TIMEOUT = 5


def get_db():
    client = MongoClient(os.environ.get("MONGO_URI", "mongodb://localhost:27017"))
    return client[os.environ.get("DB_NAME", "booking_db")]


class Services:
    """HTTP calls to the other microservices (swapped for fakes in tests)."""

    def __init__(self):
        self.location_url = os.environ.get("LOCATION_URL", "http://localhost:8003")
        self.weather_url = os.environ.get("WEATHER_URL", "http://localhost:8002")

    def get_room(self, room_id):
        r = requests.get(f"{self.location_url}/rooms/{room_id}", timeout=TIMEOUT)
        return r.json()["room"] if r.status_code == 200 else None

    def get_temp(self, location_id, date):
        r = requests.get(
            f"{self.weather_url}/forecast",
            params={"location": location_id, "date": date},
            timeout=TIMEOUT,
        )
        body = r.json()
        if r.status_code != 200:
            raise ValueError(body.get("message", "Weather service error"))
        return body["temp"]


class Queue:
    """Puts booking messages on an SQS queue. If no queue URL is set (e.g. when
    running the unit tests) it just logs and moves on."""

    def __init__(self):
        self.url = os.environ.get("QUEUE_URL")
        self.client = None
        if self.url:
            import boto3

            # endpoint_url lets us point at localstack when developing locally.
            self.client = boto3.client(
                "sqs",
                region_name=os.environ.get("AWS_REGION", "eu-west-2"),
                endpoint_url=os.environ.get("SQS_ENDPOINT") or None,
            )

    def send(self, message):
        if not self.client:
            log.info("No queue configured, skipping confirmation for %s", message["booking_id"])
            return False
        self.client.send_message(QueueUrl=self.url, MessageBody=json.dumps(message))
        return True


def parse_date(value, today):
    if not value or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return None, "Date must be in YYYY-MM-DD format"
    try:
        date = dt.date.fromisoformat(value)
    except ValueError:
        return None, "Date must be in YYYY-MM-DD format"
    if date < today:
        return None, "Date must be today or in the future"
    return date.isoformat(), None


def booking_out(b):
    out = {k: v for k, v in b.items() if k != "_id"}
    out["id"] = str(b["_id"])
    if isinstance(out.get("created_at"), dt.datetime):
        out["created_at"] = out["created_at"].isoformat()
    return out


def create_app(db=None, services=None, queue=None, today=None):
    app = Flask(__name__)
    db = db if db is not None else get_db()
    services = services or Services()
    queue = queue or Queue()
    get_today = today or (lambda: dt.datetime.now(dt.timezone.utc).date())
    db.bookings.create_index([("room_id", 1), ("date", 1)], unique=True)
    db.bookings.create_index("user_id")
    # Cosmos DB only sorts on indexed fields, so index everything we sort by.
    db.bookings.create_index("date")
    db.bookings.create_index([("date", 1), ("location_id", 1)])

    def err(message, code):
        return jsonify(status="error", message=message), code

    def quote_for(room_id, date_value):
        """Return (quote, error_response)."""
        date, problem = parse_date(date_value, get_today())
        if problem:
            return None, err(problem, 400)
        room = services.get_room(room_id)
        if not room:
            return None, err("Room not found", 404)
        try:
            temp = services.get_temp(room["location_id"], date)
        except (ValueError, requests.RequestException) as exc:
            return None, err(f"Could not get forecast: {exc}", 502)
        price, percent = final_price(room["base_price"], temp)
        return {
            "room_id": room["id"],
            "room_name": room["name"],
            "location_id": room["location_id"],
            "location_name": room.get("location_name", room["location_id"]),
            "capacity": room["capacity"],
            "date": date,
            "temp": temp,
            "base_price": room["base_price"],
            "surcharge_pct": percent,
            "final_price": price,
        }, None

    @app.get("/health")
    def health():
        return jsonify(status="ok", service="booking", version=os.environ.get("APP_VERSION", "dev"))

    @app.get("/quote")
    def quote():
        q, problem = quote_for(request.args.get("room_id"), request.args.get("date"))
        if problem:
            return problem
        q["available"] = db.bookings.find_one({"room_id": q["room_id"], "date": q["date"]}) is None
        return jsonify(status="success", quote=q)

    @app.get("/availability")
    def availability():
        date, problem = parse_date(request.args.get("date"), get_today())
        if problem:
            return err(problem, 400)
        query = {"date": date}
        if request.args.get("location"):
            query["location_id"] = request.args["location"]
        booked = sorted(b["room_id"] for b in db.bookings.find(query, {"room_id": 1}))
        return jsonify(status="success", date=date, booked_room_ids=booked)

    @app.post("/bookings")
    @require_auth()
    def create_booking():
        data = request.get_json(silent=True) or {}
        q, problem = quote_for(data.get("room_id"), data.get("date"))
        if problem:
            return problem
        attendees = data.get("attendees")
        if attendees is not None:
            try:
                attendees = int(attendees)
            except (TypeError, ValueError):
                return err("attendees must be a number", 400)
            if attendees < 1 or attendees > q["capacity"]:
                return err(f"Room holds up to {q['capacity']} guests", 400)
        booking = {
            **q,
            "attendees": attendees,
            "user_id": g.user["sub"],
            "user_email": g.user["email"],
            "user_name": g.user["name"],
            "created_at": dt.datetime.now(dt.timezone.utc),
        }
        try:
            result = db.bookings.insert_one(booking)
        except errors.DuplicateKeyError:
            return err("This room is already booked on that date", 409)
        booking["_id"] = result.inserted_id
        out = booking_out(booking)
        queued = queue.send(
            {
                "booking_id": out["id"],
                "email": out["user_email"],
                "name": out["user_name"],
                "room": out["room_name"],
                "location": out["location_name"],
                "date": out["date"],
                "final_price": out["final_price"],
            }
        )
        log.info("Booking %s saved (queued=%s)", out["id"], queued)
        return jsonify(status="success", booking=out), 201

    @app.get("/bookings/me")
    @require_auth()
    def my_bookings():
        rows = db.bookings.find({"user_id": g.user["sub"]}).sort("date", 1)
        return jsonify(status="success", bookings=[booking_out(b) for b in rows])

    @app.get("/bookings")
    @require_auth(admin=True)
    def all_bookings():
        query = {}
        for field in ("date", "location_id"):
            if request.args.get(field):
                query[field] = request.args[field]
        rows = db.bookings.find(query).sort([("date", 1), ("location_id", 1)])
        return jsonify(status="success", bookings=[booking_out(b) for b in rows])

    return app


if __name__ == "__main__":
    create_app().run(host="0.0.0.0", port=int(os.environ.get("PORT", 8000)))
