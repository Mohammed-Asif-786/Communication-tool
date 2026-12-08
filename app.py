"""Flask app factory, authenticated practice API, and report export."""

import math
import os
import re
import secrets
from datetime import UTC, datetime, timedelta
from random import choice

from dotenv import load_dotenv
from flask import Flask, Response, abort, g, jsonify, render_template, request, session
from flask_cors import CORS
from sqlalchemy import event
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash

from analyzer import analyze, optional_coaching
from models import PracticeSession, Report, User, db

PROMPTS = {
    "interview": [
        "Tell me about a time you solved a difficult problem.",
        "Describe a mistake and what you changed afterward.",
        "How do you prioritize when several deadlines overlap?",
    ],
    "presentation": [
        "Explain a tool you use often to an audience hearing about it for the first time.",
        "Make the case for one improvement to your workplace or school.",
        "Summarize a recent project in a one-minute presentation.",
    ],
    "casual": [
        "Recommend a favorite place to someone who has never visited.",
        "Describe a small habit that makes your day better.",
        "Tell a friend about an unexpected thing you learned.",
    ],
    "writing": [
        "Write an email asking to reschedule a meeting and propose two times.",
        "Summarize a project delay and recommend a next step.",
        "Write a polite follow-up after receiving no reply to a request.",
    ],
}
TWISTERS = [
    "Red lorry, yellow lorry.",
    "Six sleek swans swam swiftly south.",
    "Fresh fried fish, fish fresh fried.",
]
IMPROMPTU = [
    "What would you teach in a free ten-minute class?",
    "Describe a simple object that deserves a redesign.",
    "Which small decision had a surprisingly big effect on you?",
]
DRILLS = [
    "Explain a hobby and take a silent breath whenever you are about to say “um”.",
    "Give a recommendation. Replace “like” with a pause when you need time to think.",
    "Describe your morning. Replace a filler “so” with a pause before starting a new idea.",
]
USERNAME = re.compile(r"[a-z0-9_]{3,32}")
SURROGATE = re.compile(r"[\ud800-\udfff]")
SUMMARY = (
    PracticeSession.id, PracticeSession.mode, PracticeSession.prompt,
    PracticeSession.duration, PracticeSession.created_at,
    Report.score, Report.wpm, Report.filler_count,
)


def create_app(test_config=None):
    load_dotenv()
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=os.getenv("SECRET_KEY") or secrets.token_hex(32),
        SQLALCHEMY_DATABASE_URI="sqlite:///communication.db",
        MAX_CONTENT_LENGTH=64 * 1024,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        TRUSTED_HOSTS=["127.0.0.1", "localhost", "[::1]"],
        OPENAI_API_KEY=os.getenv("OPENAI_API_KEY", "").strip(),
        OPENAI_MODEL=os.getenv("OPENAI_MODEL") or "gpt-4.1-mini",
        # Flask serves the UI on the same origin by default.
        CORS_ORIGINS=(),
    )
    if test_config:
        app.config.update(test_config)
    CORS(app, resources={r"/api/.*": {"origins": app.config["CORS_ORIGINS"]}},
         supports_credentials=True)
    os.makedirs(app.instance_path, exist_ok=True)
    db.init_app(app)
    with app.app_context():
        event.listen(db.engine, "connect", enable_sqlite_foreign_keys)
        db.create_all()

    @app.errorhandler(HTTPException)
    def http_error(error):
        if not request.path.startswith("/api/"):
            return error
        response = error.get_response()
        response.set_data(app.json.dumps({"error": error.description}))
        response.mimetype = "application/json"
        return response

    @app.errorhandler(SQLAlchemyError)
    def database_error(error):
        db.session.rollback()
        app.logger.error("Database operation failed (%s).", type(error).__name__)
        return jsonify(error="The database operation failed. Please try again."), 500

    @app.before_request
    def prepare_api():
        if not request.path.startswith("/api/") or request.method == "OPTIONS":
            return
        if request.method == "POST":
            origin = request.headers.get("Origin")
            allowed = (request.host_url.rstrip("/"), *app.config["CORS_ORIGINS"])
            if origin is not None and origin not in allowed:
                abort(403, "This request came from an untrusted origin.")
            g.payload = request.get_json()
            if not isinstance(g.payload, dict):
                abort(400, "Send a JSON object.")
        user_id = session.get("user_id")
        if request.endpoint not in {"register", "login", None}:
            g.user = db.session.get(User, user_id) if user_id is not None else None
            if g.user is None:
                session.clear()
                abort(401, "Log in to continue.")

    @app.after_request
    def prevent_api_caching(response):
        if request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.post("/api/register")
    def register():
        username, password = credentials()
        user = User(username=username, password_hash=generate_password_hash(password))
        db.session.add(user)
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            abort(409, "That username is already taken.")
        sign_in(user)
        return jsonify(username=user.username), 201

    @app.post("/api/login")
    def login():
        username, password = credentials()
        user = db.session.scalar(db.select(User).where(User.username == username))
        if user is None or not check_password_hash(user.password_hash, password):
            abort(401, "Incorrect username or password.")
        sign_in(user)
        return jsonify(username=user.username)

    @app.post("/api/logout")
    def logout():
        session.clear()
        return jsonify(message="Logged out.")

    @app.get("/api/me")
    def me():
        return jsonify(username=g.user.username)

    @app.get("/api/prompt")
    def prompt():
        mode = request.args.get("mode")
        if mode not in PROMPTS:
            abort(400, "Choose interview, presentation, casual, or writing.")
        return jsonify(mode=mode, prompt=choice(PROMPTS[mode]))

    @app.get("/api/exercises")
    def exercises():
        today = datetime.now(UTC).date()
        day = today.toordinal()
        return jsonify(
            date=today.isoformat(),
            tongue_twister=TWISTERS[day % len(TWISTERS)],
            impromptu_topic=IMPROMPTU[day % len(IMPROMPTU)],
            impromptu_seconds=60,
            filler_drill=DRILLS[day % len(DRILLS)],
        )

    @app.post("/api/analyze")
    def analyze_response():
        mode = g.payload.get("mode")
        if not isinstance(mode, str) or mode not in PROMPTS:
            abort(400, "Choose a supported practice mode.")
        prompt_text = required_text("prompt", 500)
        transcript = required_text("transcript", 10_000)
        duration = g.payload.get("duration")
        if type(duration) not in (int, float) or not 1 <= duration <= 3600:
            abort(400, "Duration must be a number from 1 to 3600 seconds.")
        try:
            result = analyze(transcript, duration, mode)
        except ValueError as error:
            abort(400, str(error))

        user_id = g.user.id
        # Release the authentication read before waiting on an optional remote API.
        db.session.rollback()
        result["coaching"] = optional_coaching(
            transcript, mode, app.config["OPENAI_API_KEY"], app.config["OPENAI_MODEL"]
        )
        summary_keys = ("wpm", "filler_count", "vocab_richness", "readability", "sentiment", "score")
        report = Report(
            **{key: result[key] for key in summary_keys},
            tips_json=result["tips"],
            details={key: value for key, value in result.items()
                     if key not in summary_keys and key != "tips"},
        )
        attempt = PracticeSession(
            user_id=user_id, mode=mode, prompt=prompt_text, transcript=transcript,
            duration=duration, report=report,
        )
        db.session.add(attempt)
        db.session.commit()
        return jsonify(full_report(attempt)), 201

    @app.get("/api/history")
    def history():
        raw_page = request.args.get("page", "1")
        if not re.fullmatch(r"[0-9]{1,7}", raw_page) or int(raw_page) < 1:
            abort(400, "Page must be a positive integer of up to seven digits.")
        page = int(raw_page)
        rows = db.session.execute(summary_query().offset((page - 1) * 20).limit(21))
        items = [serialize_summary(row) for row in rows]
        return jsonify(sessions=items[:20], page=page, has_more=len(items) > 20)

    @app.get("/api/stats")
    def stats():
        items = [serialize_summary(row) for row in db.session.execute(summary_query())]
        speaking = [item["wpm"] for item in items if item["mode"] != "writing"]
        days = {item["created_at"][:10] for item in items}
        day = datetime.now(UTC).date()
        if day.isoformat() not in days:
            day -= timedelta(days=1)
        streak = 0
        while day.isoformat() in days:
            streak += 1
            day -= timedelta(days=1)
        return jsonify(
            total_sessions=len(items),
            average_pace=round(math.fsum(speaking) / len(speaking), 1) if speaking else None,
            streak=streak,
            best=max(items, key=lambda item: item["score"], default=None),
            worst=min(items, key=lambda item: item["score"], default=None),
            trend=[{key: item[key] for key in ("id", "created_at", "score", "filler_count")}
                   for item in reversed(items)],
        )

    @app.get("/api/report/<int:session_id>")
    def get_report(session_id):
        # Bound the value to SQLite's signed integer range before binding it.
        if session_id > 2**63 - 1:
            abort(404, "Session not found.")
        attempt = db.session.scalar(db.select(PracticeSession).where(
            PracticeSession.id == session_id, PracticeSession.user_id == g.user.id
        ))
        if attempt is None or attempt.report is None:
            abort(404, "Session not found.")
        data = full_report(attempt)
        if request.args.get("download") == "1":
            return Response(
                report_text(data), content_type="text/plain; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="session-{session_id}.txt"'},
            )
        return jsonify(data)

    return app


def enable_sqlite_foreign_keys(connection, _record):
    connection.execute("PRAGMA foreign_keys = ON").close()


def required_text(name, limit):
    value = g.payload.get(name)
    if (not isinstance(value, str) or not value.strip()
            or len(value) > limit or SURROGATE.search(value)):
        abort(400, f"{name.capitalize()} must contain 1–{limit} characters.")
    return value.strip()


def credentials():
    username = required_text("username", 32).lower()
    password = g.payload.get("password")
    if not USERNAME.fullmatch(username):
        abort(400, "Use 3–32 letters, digits, or underscores for the username.")
    if (not isinstance(password, str) or not 8 <= len(password) <= 128
            or SURROGATE.search(password)):
        abort(400, "Use a password with 8–128 characters.")
    return username, password


def sign_in(user):
    session.clear()
    session["user_id"] = user.id


def summary_query():
    return (
        db.select(*SUMMARY).join(Report, PracticeSession.id == Report.session_id)
        .where(PracticeSession.user_id == g.user.id)
        .order_by(PracticeSession.created_at.desc(), PracticeSession.id.desc())
    )


def serialize_summary(row):
    data = dict(row._mapping)
    data["created_at"] = utc_iso(data["created_at"])
    return data


def utc_iso(value):
    return value.replace(tzinfo=UTC).isoformat()


def full_report(attempt):
    return {
        "id": attempt.id, "mode": attempt.mode, "prompt": attempt.prompt,
        "transcript": attempt.transcript, "duration": attempt.duration,
        "created_at": utc_iso(attempt.created_at), "report": attempt.report.as_dict(),
    }


def report_text(data):
    report = data["report"]
    fillers = ", ".join(f"{item['word']} ({item['count']})" for item in report["fillers"])
    repeats = ", ".join(f"{item['word']} ({item['count']})" for item in report["repetition"])
    lines = [
        f"Communication practice report #{data['id']}", f"Date: {data['created_at']}",
        f"Mode: {data['mode']}", f"Prompt: {data['prompt']}", "",
        f"Duration: {data['duration']:g} seconds",
        f"Score: {report['score']}/100", report["score_formula"],
        *(f"- {key.title()}: {part['score']}/100 (weight {part['weight']})"
          for key, part in report["score_breakdown"].items()),
        f"Pace: {report['wpm']} WPM. {report['pace_feedback']}",
        f"Words: {report['word_count']}",
        f"Fillers: {report['filler_count']}" + (f" — {fillers}" if fillers else ""),
        f"Vocabulary richness: {report['vocab_richness']:.1%}",
        f"Average sentence length: {report['average_sentence_length']} words",
        f"Estimated reading ease: {report['readability']}/100",
        f"Tone: {report['sentiment']}", f"Repeated words: {repeats or 'None flagged'}",
        "", "Clarity hints", *(report["hints"] or ["None flagged."]),
        "", "Practice tips", *(f"{i}. {tip}" for i, tip in enumerate(report["tips"], 1)),
    ]
    if report.get("coaching"):
        lines.extend(["", "Optional coaching", report["coaching"]])
    lines.extend(["", "Transcript", data["transcript"], ""])
    return "\n".join(lines)


if __name__ == "__main__":
    create_app().run(host="127.0.0.1", port=5000)
