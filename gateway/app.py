"""Serve the Pod 01 calendar and live status on the local Flask dashboard.

Convert Helsinki booking times to UTC and pass reservation changes to
booking.py. Read the latest reports and events from SQLite for display.
The MQTT gateway handles timed decisions even when the browser is closed.
"""

import argparse
from dataclasses import asdict
from datetime import date, datetime, timedelta, timezone
import secrets
from zoneinfo import ZoneInfo

from flask import Flask, abort, flash, g, redirect, render_template, request, session, url_for

import timers
from booking import cancel, create, utc_text
from database import DEFAULT_DB, open_database, parse_calendar_args
from mqtt_handler import STALE_SECONDS

LOCAL = ZoneInfo("Europe/Helsinki")


def local_start(day, clock):
    wall = datetime.strptime(f"{day} {clock}", "%Y-%m-%d %H:%M")
    local = wall.replace(tzinfo=LOCAL)
    if local.utcoffset() != local.replace(fold=1).utcoffset():
        raise ValueError("Choose a time outside the daylight saving clock change.")
    return local.astimezone(timezone.utc)


def display_label(sample, fresh):
    """Presentation only. Booking decisions use Gateway.occupancy independently."""
    if sample is None:
        return "Awaiting data"
    if not fresh:
        return "Offline"
    health = sample["sensor_health"]
    state = sample["occupancy"]
    if health == "FAILED":
        return "Sensor fault"
    if state == "WAITING":
        return "Initializing"
    if state == "CHECKING":
        return "Checking"
    if health != "OK":
        return "Unknown"
    return {"VACANT": "Vacant", "OCCUPIED": "Occupied",
            "POSSIBLY_VACANT": "Occupied — verifying vacancy"}.get(state, "Unknown")


def snapshot(db, day, now):
    start = datetime.combine(day, datetime.min.time(), LOCAL)
    stop = start + timedelta(days=1)
    bookings = db.execute("""
        SELECT * FROM booking_states WHERE start_utc < ? AND end_utc > ?
        ORDER BY start_utc, id
    """, (utc_text(stop), utc_text(start))).fetchall()
    active = db.execute("""
        SELECT title, state FROM booking_states WHERE start_utc <= ? AND end_utc > ?
        AND state NOT IN ('COMPLETED', 'CANCELLED', 'RELEASED')
    """, (utc_text(now), utc_text(now))).fetchone()
    upcoming = db.execute("""
        SELECT title, start_utc FROM booking_states
        WHERE state = 'SCHEDULED' AND start_utc > ? ORDER BY start_utc LIMIT 1
    """, (utc_text(now),)).fetchone()
    sample = db.execute("SELECT * FROM telemetry ORDER BY id DESC LIMIT 1").fetchone()
    age = (now - datetime.fromisoformat(sample["received_utc"])).total_seconds() if sample else None
    fresh = age is not None and 0 <= age < STALE_SECONDS
    label = display_label(sample, fresh)
    tone = "VACANT" if label == "Vacant" else "OCCUPIED" if label.startswith("Occupied") else "UNKNOWN"
    events = db.execute("""
        SELECT e.occurred_utc, e.event, r.title FROM booking_events e
        JOIN reservations r ON r.id=e.reservation_id ORDER BY e.id DESC LIMIT 5
    """).fetchall()
    return dict(upcoming=upcoming, day=day, bookings=bookings, active=active, label=label, tone=tone,
                sample=sample, fresh=fresh, age=int(age) if fresh else None,
                events=events, now=utc_text(now), today=now.astimezone(LOCAL).date())


def create_app(path=DEFAULT_DB, *, quick_demo=False):
    import sqlite3
    app = Flask(__name__)
    app.config.update(SECRET_KEY=secrets.token_hex(32), TRUSTED_HOSTS=["127.0.0.1", "localhost"],
                      MAX_CONTENT_LENGTH=8192, SESSION_COOKIE_SAMESITE="Strict")

    def connection():
        if "db" not in g:
            g.db = open_database(path)
            g.db.row_factory = sqlite3.Row
            if quick_demo:
                timers.initialize(g.db)
        return g.db

    @app.teardown_appcontext
    def close(error):
        if "db" in g:
            g.db.close()

    @app.template_filter("local")
    def local(value, fmt="%H:%M"):
        return datetime.fromisoformat(value).astimezone(LOCAL).strftime(fmt)

    def require_token():
        if not session.get("token") or request.form.get("token") != session["token"]:
            abort(403, "Refresh the dashboard and try again.")

    def timer_data():
        db = connection()
        settings = timers.load(db)
        return dict(settings=settings, sync=timers.status(db, settings, STALE_SECONDS))

    if quick_demo:
        @app.route("/developer", methods=["GET", "POST"])
        def developer():
            if request.method == "POST":
                require_token()
                try:
                    settings = timers.parse_form(request.form)
                    timers.save(connection(), settings)
                    flash("Timers saved for the test calendar.", "ok")
                except ValueError as error:
                    flash(str(error), "error")
                return redirect(url_for("developer"), code=303)
            session.setdefault("token", secrets.token_hex(24))
            response = app.make_response(render_template(
                "developer.html", quick_demo=True, fields=timers.FIELDS,
                presets=[asdict(timers.NORMAL), asdict(timers.QUICK)], **timer_data()))
            response.headers["Cache-Control"] = "no-store"
            return response

        @app.get("/developer/status")
        def timer_status():
            response = app.make_response(render_template("timer_status.html", **timer_data()))
            response.headers["Cache-Control"] = "no-store"
            return response

    @app.get("/", endpoint="home")
    @app.get("/live")
    def dashboard():
        now = datetime.now(LOCAL)
        try:
            day = date.fromisoformat(request.args.get("day", now.date().isoformat()))
            data = snapshot(connection(), day, now)
        except (ValueError, OverflowError):
            abort(400)
        session.setdefault("token", secrets.token_hex(24))
        if quick_demo:
            data.update(timer_data())
        lead = timedelta(minutes=2 if quick_demo else 10)
        default = (now + lead).strftime("%H:%M") if day == now.date() else "09:00"
        response = app.make_response(render_template(
            "live.html" if request.path == "/live" else "index.html",
            default=default, quick_demo=quick_demo, **data))
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.post("/bookings")
    @app.post("/bookings/<int:number>/cancel")
    def change(number=None):
        require_token()
        day = request.form["day"]
        try:
            day = date.fromisoformat(day).isoformat()
        except ValueError:
            abort(400)
        try:
            if number is None:
                start = local_start(day, request.form["clock"])
                minutes = int(request.form["minutes"])
                if not 1 <= minutes <= 1440:
                    raise ValueError("Choose a duration between 1 and 1440 minutes.")
                number = create(connection(), request.form["title"], start, start + timedelta(minutes=minutes))
                flash(f"Reservation #{number} created.", "ok")
            else:
                cancel(connection(), number)
                flash(f"Reservation #{number} cancelled.", "ok")
        except (ValueError, OverflowError) as error:
            flash(str(error), "error")
        return redirect(url_for("home", day=day), code=303)

    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=5000)
    args = parse_calendar_args(parser)
    create_app(args.db, quick_demo=args.quick_demo).run(host="127.0.0.1", port=args.port)
