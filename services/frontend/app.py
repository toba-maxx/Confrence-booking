"""Front-end: server-rendered pages (Flask + Jinja2) that call the other services."""

import datetime as dt
import os

import requests
from flask import Flask, flash, redirect, render_template, request, session, url_for

TIMEOUT = 8


class Api:
    """Thin client for the backend services (swapped for a fake in tests)."""

    def __init__(self):
        self.urls = {
            "auth": os.environ.get("AUTH_URL", "http://localhost:8001"),
            "weather": os.environ.get("WEATHER_URL", "http://localhost:8002"),
            "locations": os.environ.get("LOCATION_URL", "http://localhost:8003"),
            "booking": os.environ.get("BOOKING_URL", "http://localhost:8004"),
        }

    def call(self, service, method, path, token=None, **kwargs):
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        try:
            r = requests.request(
                method, self.urls[service] + path, headers=headers, timeout=TIMEOUT, **kwargs
            )
            return r.status_code, r.json()
        except (requests.RequestException, ValueError):
            return 503, {"status": "error", "message": f"{service} service unavailable"}


def create_app(api=None):
    app = Flask(__name__)
    app.json.sort_keys = False  # show API JSON in its original field order
    app.secret_key = os.environ.get("SESSION_SECRET", "dev-session-secret")
    api = api or Api()

    def token():
        return session.get("token")

    def today():
        return dt.datetime.now(dt.timezone.utc).date().isoformat()

    def login_required():
        if not token():
            flash("Please log in first.", "error")
            return redirect(url_for("login", next=request.full_path))
        return None

    @app.context_processor
    def inject_user():
        return {
            "user": session.get("user"),
            "today": today(),
            "version": os.environ.get("APP_VERSION", "dev"),
        }

    @app.get("/health")
    def health():
        return {
            "status": "ok",
            "service": "frontend",
            "version": os.environ.get("APP_VERSION", "dev"),
        }

    @app.get("/")
    def index():
        _, body = api.call("locations", "GET", "/locations")
        locations = body.get("locations", [])
        location = request.args.get("location", "")
        date = request.args.get("date", "")
        min_capacity = request.args.get("min_capacity", "")
        results, forecast, problem = [], None, None
        if location and date:
            params = {"location": location}
            if min_capacity:
                params["min_capacity"] = min_capacity
            _, rooms = api.call("locations", "GET", "/rooms", params=params)
            status, avail = api.call(
                "booking", "GET", "/availability", params={"date": date, "location": location}
            )
            if status != 200:
                problem = avail.get("message", "Could not check availability")
            else:
                booked = set(avail["booked_room_ids"])
                for room in rooms.get("rooms", []):
                    s, q = api.call(
                        "booking", "GET", "/quote", params={"room_id": room["id"], "date": date}
                    )
                    if s != 200:
                        problem = q.get("message", "Could not get a price")
                        break
                    quote = q["quote"]
                    quote["available"] = room["id"] not in booked
                    forecast = quote["temp"]
                    results.append(quote)
        if problem:
            flash(problem, "error")
        return render_template(
            "index.html",
            locations=locations,
            results=results,
            forecast=forecast,
            selected={"location": location, "date": date, "min_capacity": min_capacity},
        )

    @app.get("/room/<room_id>")
    def room_detail(room_id):
        date = request.args.get("date") or today()
        status, body = api.call("locations", "GET", "/rooms/" + room_id)
        if status != 200:
            flash("Room not found.", "error")
            return redirect(url_for("index"))
        room = body["room"]
        s, q = api.call("booking", "GET", "/quote", params={"room_id": room_id, "date": date})
        quote = q.get("quote") if s == 200 else None
        return render_template("room.html", room=room, quote=quote, date=date)

    @app.post("/book")
    def book():
        redirect_resp = login_required()
        if redirect_resp:
            return redirect_resp
        payload = {"room_id": request.form["room_id"], "date": request.form["date"]}
        if request.form.get("attendees"):
            payload["attendees"] = request.form["attendees"]
        status, body = api.call("booking", "POST", "/bookings", token=token(), json=payload)
        if status == 201:
            b = body["booking"]
            flash(
                f"Booked {b['room_name']} ({b['location_name']}) on {b['date']} "
                f"for £{b['final_price']:.2f}.",
                "success",
            )
            return redirect(url_for("my_bookings"))
        if status == 401:
            session.clear()
            flash("Your session has expired. Please log in again.", "error")
            return redirect(url_for("login"))
        flash(body.get("message", "Booking failed"), "error")
        return redirect(
            url_for("index", location=request.form.get("location"), date=request.form["date"])
        )

    @app.get("/my-bookings")
    def my_bookings():
        redirect_resp = login_required()
        if redirect_resp:
            return redirect_resp
        _, body = api.call("booking", "GET", "/bookings/me", token=token())
        return render_template("bookings.html", bookings=body.get("bookings", []), admin=False)

    @app.get("/admin/bookings")
    def admin_bookings():
        redirect_resp = login_required()
        if redirect_resp:
            return redirect_resp
        if session["user"]["role"] != "admin":
            flash("Admins only.", "error")
            return redirect(url_for("index"))
        params = {k: v for k, v in request.args.items() if k in ("date", "location_id") and v}
        _, body = api.call("booking", "GET", "/bookings", token=token(), params=params)
        _, locs = api.call("locations", "GET", "/locations")
        return render_template(
            "bookings.html",
            bookings=body.get("bookings", []),
            admin=True,
            locations=locs.get("locations", []),
            filters=params,
        )

    @app.route("/forecast", methods=["GET"])
    def forecast():
        redirect_resp = login_required()
        if redirect_resp:
            return redirect_resp
        if session["user"]["role"] != "admin":
            flash("Admins only.", "error")
            return redirect(url_for("index"))
        _, body = api.call("locations", "GET", "/locations")
        result = None
        loc, date = request.args.get("location"), request.args.get("date")
        if loc and date:
            _, result = api.call(
                "weather", "GET", "/forecast", params={"location": loc, "date": date}
            )
        return render_template("forecast.html", locations=body.get("locations", []), result=result)

    def finish_login(tok):
        _, me = api.call("auth", "GET", "/me", token=tok)
        session["token"] = tok
        session["user"] = me["user"]

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            status, body = api.call(
                "auth",
                "POST",
                "/login",
                json={"email": request.form["email"], "password": request.form["password"]},
            )
            if status == 200:
                finish_login(body["token"])
                flash(f"Welcome back, {session['user']['name']}.", "success")
                nxt = request.args.get("next") or url_for("index")
                return redirect(nxt if nxt.startswith("/") else url_for("index"))
            flash(body.get("message", "Login failed"), "error")
        return render_template("login.html", mode="login")

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if request.method == "POST":
            status, body = api.call(
                "auth",
                "POST",
                "/register",
                json={k: request.form[k] for k in ("name", "email", "password")},
            )
            if status == 201:
                finish_login(body["token"])
                flash("Account created.", "success")
                return redirect(url_for("index"))
            flash(body.get("message", "Registration failed"), "error")
        return render_template("login.html", mode="register")

    @app.get("/logout")
    def logout():
        session.clear()
        flash("Logged out.", "success")
        return redirect(url_for("index"))

    return app


if __name__ == "__main__":
    create_app().run(host="0.0.0.0", port=int(os.environ.get("PORT", 8000)))
