"""JWT checks shared by protected endpoints (each service keeps its own copy)."""

import os
from functools import wraps

import jwt
from flask import g, jsonify, request


def _secret():
    return os.environ.get("JWT_SECRET", "dev-only-jwt-secret-change-me-in-production")


def require_auth(admin=False):
    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            token = request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
            try:
                g.user = jwt.decode(token, _secret(), algorithms=["HS256"])
            except jwt.PyJWTError:
                return jsonify(status="error", message="Login required"), 401
            if admin and g.user.get("role") != "admin":
                return jsonify(status="error", message="Admin only"), 403
            return view(*args, **kwargs)

        return wrapper

    return decorator
