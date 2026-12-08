"""Flask application: configuration, shared request hooks and blueprint registration.

The routes live in feature blueprints under ``mini_shop/blueprints`` (CMP-01,
PB-048). In the sequence diagrams, the "Route/Controller" lifelines are those
blueprints; shared session and CSRF handling is in ``mini_shop/helpers.py``.
"""

import os
from datetime import timedelta

from flask import Flask, get_flashed_messages, render_template, session
from sqlalchemy.exc import SQLAlchemyError

from .blueprints import account, admin, cart, catalog, checkout, wishlist
from .blueprints import admin_customers, admin_orders  # noqa: F401  (add their routes to the admin blueprint)
from .helpers import close_db, ensure_csrf_token, get_active_cart, get_current_customer


app = Flask(
    __name__,
    template_folder="../templates",
    static_folder="../static",
)
app.config.update(
    SECRET_KEY=os.getenv("SECRET_KEY", "dev-only-change-me"),
    PERMANENT_SESSION_LIFETIME=timedelta(minutes=30),
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=False,  # Change to True when deployed with HTTPS.
)

for blueprint_module in (catalog, cart, checkout, account, wishlist, admin):
    app.register_blueprint(blueprint_module.bp)

app.before_request(ensure_csrf_token)
app.teardown_appcontext(close_db)


@app.context_processor
def shared_page_values():
    messages = [
        {"category": category, "text": text}
        for category, text in get_flashed_messages(with_categories=True)
    ]
    try:
        cart_count = get_active_cart().count()
    except SQLAlchemyError:
        cart_count = 0
    return {
        "csrf_token": session.get("csrf_token", ""),
        "messages": messages,
        "cart_count": cart_count,
        "current_admin": session.get("admin_username"),
        "current_customer": get_current_customer(),
    }


@app.route("/api/health")
def health_check():
    return {"status": "ok"}


@app.errorhandler(400)
def bad_request(error):
    # Most 400s are a failed CSRF check: a stale form after the 30-minute session
    # expiry, or a forged cross-site request (NFR-SEC-03, UC-04 4b). Nothing was changed.
    return render_template("400.html"), 400


@app.errorhandler(404)
def not_found(error):
    return render_template("404.html"), 404
