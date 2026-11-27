"""Location and Room Management Service: locations, rooms and seed data."""

import json
import os
import re

from flask import Flask, g, jsonify, request
from pymongo import MongoClient, errors

from auth_utils import require_auth

HERE = os.path.dirname(os.path.abspath(__file__))
SEED_FILE = os.environ.get("SEED_FILE") or next(
    p
    for p in (
        os.path.join(HERE, "seed", "locations.json"),
        os.path.join(HERE, "..", "..", "seed", "locations.json"),
    )
    if os.path.exists(p)
)


def get_db():
    client = MongoClient(os.environ.get("MONGO_URI", "mongodb://localhost:27017"))
    return client[os.environ.get("DB_NAME", "location_db")]


def seed(db, path=SEED_FILE):
    """Load seed locations and rooms the first time the service starts."""
    if db.locations.count_documents({}) > 0:
        return
    with open(path) as f:
        for loc in json.load(f):
            rooms = loc.pop("rooms")
            try:
                db.locations.insert_one(loc)
                for room in rooms:
                    db.rooms.insert_one({**room, "location_id": loc["_id"]})
            except errors.DuplicateKeyError:
                pass  # another worker seeded it first


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def room_out(room, loc=None):
    out = {
        "id": room["_id"],
        "name": room["name"],
        "capacity": room["capacity"],
        "base_price": room["base_price"],
        "location_id": room["location_id"],
        "amenities": room.get("amenities", []),
    }
    if loc:
        out["location_name"] = loc["name"]
    return out


def validate_room(data, partial=False):
    clean = {}
    if "name" in data or not partial:
        name = (data.get("name") or "").strip()
        if not name:
            return None, "Room name is required"
        clean["name"] = name
    for field in ("capacity", "base_price"):
        if field in data or not partial:
            try:
                value = float(data.get(field)) if field == "base_price" else int(data.get(field))
            except (TypeError, ValueError):
                return None, f"{field} must be a number"
            if value <= 0:
                return None, f"{field} must be greater than 0"
            clean[field] = value
    return clean, None


def create_app(db=None):
    app = Flask(__name__)
    db = db if db is not None else get_db()
    # Cosmos DB only sorts on indexed fields, so index everything we sort by.
    db.locations.create_index("name")
    db.rooms.create_index("location_id")
    db.rooms.create_index("name")
    db.rooms.create_index([("location_id", 1), ("name", 1)])
    seed(db)

    def err(message, code):
        return jsonify(status="error", message=message), code

    @app.get("/health")
    def health():
        return jsonify(
            status="ok", service="locations", version=os.environ.get("APP_VERSION", "dev")
        )

    @app.get("/locations")
    def list_locations():
        locs = [
            {"id": loc["_id"], "name": loc["name"], "address": loc.get("address", "")}
            for loc in db.locations.find().sort("name", 1)
        ]
        return jsonify(status="success", locations=locs)

    @app.get("/locations/<loc_id>")
    def get_location(loc_id):
        loc = db.locations.find_one({"_id": loc_id})
        if not loc:
            return err("Location not found", 404)
        rooms = [room_out(r) for r in db.rooms.find({"location_id": loc_id}).sort("name", 1)]
        return jsonify(
            status="success",
            location={"id": loc["_id"], "name": loc["name"], "address": loc.get("address", "")},
            rooms=rooms,
        )

    @app.get("/rooms")
    def list_rooms():
        query = {}
        if request.args.get("location"):
            query["location_id"] = request.args["location"]
        if request.args.get("min_capacity"):
            try:
                query["capacity"] = {"$gte": int(request.args["min_capacity"])}
            except ValueError:
                return err("min_capacity must be a number", 400)
        locs = {loc["_id"]: loc for loc in db.locations.find()}
        rooms = [
            room_out(r, locs.get(r["location_id"]))
            for r in db.rooms.find(query).sort([("location_id", 1), ("name", 1)])
        ]
        return jsonify(status="success", rooms=rooms)

    @app.get("/rooms/<room_id>")
    def get_room(room_id):
        room = db.rooms.find_one({"_id": room_id})
        if not room:
            return err("Room not found", 404)
        loc = db.locations.find_one({"_id": room["location_id"]})
        return jsonify(status="success", room=room_out(room, loc))

    # ---- Admin endpoints -------------------------------------------------

    @app.post("/locations")
    @require_auth(admin=True)
    def add_location():
        data = request.get_json(silent=True) or {}
        name = (data.get("name") or "").strip()
        if not name:
            return err("Location name is required", 400)
        loc = {"_id": slug(name), "name": name, "address": data.get("address", "")}
        try:
            db.locations.insert_one(loc)
        except errors.DuplicateKeyError:
            return err("Location already exists", 409)
        return jsonify(status="success", location={"id": loc["_id"], "name": name}), 201

    @app.post("/rooms")
    @require_auth(admin=True)
    def add_room():
        data = request.get_json(silent=True) or {}
        loc = db.locations.find_one({"_id": data.get("location_id")})
        if not loc:
            return err("Location not found", 404)
        clean, problem = validate_room(data)
        if problem:
            return err(problem, 400)
        room = {
            "_id": f"{loc['_id'][:3]}-{slug(clean['name'])}",
            "location_id": loc["_id"],
            **clean,
        }
        try:
            db.rooms.insert_one(room)
        except errors.DuplicateKeyError:
            return err("Room already exists", 409)
        return jsonify(status="success", room=room_out(room, loc), created_by=g.user["email"]), 201

    @app.put("/rooms/<room_id>")
    @require_auth(admin=True)
    def update_room(room_id):
        clean, problem = validate_room(request.get_json(silent=True) or {}, partial=True)
        if problem:
            return err(problem, 400)
        if not db.rooms.find_one({"_id": room_id}):
            return err("Room not found", 404)
        db.rooms.update_one({"_id": room_id}, {"$set": clean})
        return jsonify(status="success", room=room_out(db.rooms.find_one({"_id": room_id})))

    @app.delete("/rooms/<room_id>")
    @require_auth(admin=True)
    def delete_room(room_id):
        if db.rooms.delete_one({"_id": room_id}).deleted_count == 0:
            return err("Room not found", 404)
        return jsonify(status="success")

    return app


if __name__ == "__main__":
    create_app().run(host="0.0.0.0", port=int(os.environ.get("PORT", 8000)))
