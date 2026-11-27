"""Auth Service: register, login, issue and verify JWTs."""

import os
import datetime as dt

import bcrypt
import jwt
from flask import Flask, jsonify, request
from pymongo import MongoClient, errors

JWT_ALGORITHM = "HS256"
TOKEN_HOURS = 8


def get_db():
    client = MongoClient(os.environ.get("MONGO_URI", "mongodb://localhost:27017"))
    return client[os.environ.get("DB_NAME", "auth_db")]


def hash_password(password):
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def check_password(password, hashed):
    return bcrypt.checkpw(password.encode(), hashed.encode())


def make_token(user, secret):
    now = dt.datetime.now(dt.timezone.utc)
    payload = {
        "sub": str(user["_id"]),
        "email": user["email"],
        "name": user["name"],
        "role": user["role"],
        "iat": now,
        "exp": now + dt.timedelta(hours=TOKEN_HOURS),
    }
    return jwt.encode(payload, secret, algorithm=JWT_ALGORITHM)


def seed_users(db):
    """Create the demo admin and user if they do not exist yet."""
    seeds = [
        (
            "admin@example.com",
            "Admin User",
            "admin",
            os.environ.get("SEED_ADMIN_PASSWORD", "Admin123!"),
        ),
        (
            "user@example.com",
            "Test User",
            "user",
            os.environ.get("SEED_USER_PASSWORD", "User123!"),
        ),
    ]
    for email, name, role, password in seeds:
        if db.users.find_one({"email": email}):
            continue
        try:
            db.users.insert_one(
                {
                    "email": email,
                    "name": name,
                    "role": role,
                    "password_hash": hash_password(password),
                }
            )
        except errors.DuplicateKeyError:
            pass  # another worker seeded it first


def create_app(db=None, secret=None):
    app = Flask(__name__)
    db = db if db is not None else get_db()
    secret = secret or os.environ.get("JWT_SECRET", "dev-only-jwt-secret-change-me-in-production")
    db.users.create_index("email", unique=True)
    seed_users(db)

    @app.get("/health")
    def health():
        return jsonify(status="ok", service="auth", version=os.environ.get("APP_VERSION", "dev"))

    @app.post("/register")
    def register():
        data = request.get_json(silent=True) or {}
        email = (data.get("email") or "").strip().lower()
        name = (data.get("name") or "").strip()
        password = data.get("password") or ""
        if not email or "@" not in email or not name:
            return jsonify(status="error", message="Name and a valid email are required"), 400
        if len(password) < 8:
            return jsonify(status="error", message="Password must be at least 8 characters"), 400
        user = {
            "email": email,
            "name": name,
            "role": "user",
            "password_hash": hash_password(password),
        }
        try:
            result = db.users.insert_one(user)
        except errors.DuplicateKeyError:
            return jsonify(status="error", message="Email already registered"), 409
        user["_id"] = result.inserted_id
        return jsonify(status="success", token=make_token(user, secret)), 201

    @app.post("/login")
    def login():
        data = request.get_json(silent=True) or {}
        email = (data.get("email") or "").strip().lower()
        user = db.users.find_one({"email": email})
        if not user or not check_password(data.get("password") or "", user["password_hash"]):
            return jsonify(status="error", message="Invalid email or password"), 401
        return jsonify(status="success", token=make_token(user, secret))

    @app.get("/me")
    def me():
        header = request.headers.get("Authorization", "")
        token = header.removeprefix("Bearer ").strip()
        try:
            claims = jwt.decode(token, secret, algorithms=[JWT_ALGORITHM])
        except jwt.PyJWTError:
            return jsonify(status="error", message="Invalid or expired token"), 401
        return jsonify(
            status="success",
            user={k: claims[k] for k in ("sub", "email", "name", "role")},
        )

    return app


if __name__ == "__main__":
    create_app().run(host="0.0.0.0", port=int(os.environ.get("PORT", 8000)))
