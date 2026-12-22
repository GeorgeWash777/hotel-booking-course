# Настройка приложения Flask.
import os
import secrets
from datetime import date, datetime
from decimal import Decimal

from flask import Flask, abort, redirect, render_template, request, session, url_for
import psycopg

from .web import MOSCOW, close_db, db, page_link


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        DATABASE_DSN=os.environ.get("HOTEL_DATABASE_DSN", ""),
        SECRET_KEY=os.environ.get("HOTEL_SECRET_KEY") or secrets.token_hex(32),
        MAX_CONTENT_LENGTH=64 * 1024,
    )
    if test_config:
        app.config.update(test_config)

    from .bookings import STATUSES, blueprint as bookings
    from .catalog import blueprint as catalog
    from .reports import blueprint as reports

    for blueprint in (bookings, catalog, reports):
        app.register_blueprint(blueprint)
    app.teardown_appcontext(close_db)
    app.jinja_env.globals["page_link"] = page_link
    app.jinja_env.globals["status_label"] = STATUSES

    @app.template_filter("display")
    def display_value(value):
        if value is None:
            return "—"
        if isinstance(value, datetime):
            return value.astimezone(MOSCOW).strftime("%d.%m.%Y %H:%M")
        if isinstance(value, date):
            return value.strftime("%d.%m.%Y")
        if isinstance(value, Decimal):
            return f"{value:,.2f}".replace(",", " ").replace(".", ",")
        return value

    def csrf_token():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_urlsafe(24)
        return session["csrf_token"]

    app.jinja_env.globals["csrf_token"] = csrf_token

    @app.before_request
    def verify_form_token():
        if request.method == "POST":
            expected = session.get("csrf_token", "")
            supplied = request.form.get("csrf_token", "")
            if not expected or not secrets.compare_digest(expected.encode(), supplied.encode()):
                abort(400, description="Форма устарела. Откройте её заново.")

    @app.get("/")
    def home():
        return redirect(url_for("bookings.list_bookings"))

    @app.get("/health")
    def health():
        db().execute("SELECT 1")
        return {"status": "ok"}

    @app.errorhandler(psycopg.OperationalError)
    def connection_error(error):
        app.logger.warning("PostgreSQL connection error: %s", error.sqlstate)
        return render_template("error.html", title="База недоступна",
                               message="Проверьте, запущен ли PostgreSQL и верны ли настройки подключения."), 503

    return app
