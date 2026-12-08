"""Session, authentication and CSRF helpers shared by every blueprint.

This is the "Session/CSRF Helpers" component in CMP-01 and the
"Session/Auth Helper" lifeline in the sequence diagrams (SD-02 to SD-07).
"""

import secrets
from urllib.parse import urlparse

from flask import abort, flash, g, redirect, request, session, url_for

from .cart import PersistentCart, SessionCart
from .database import SessionLocal
from .models import Customer


def get_db():
    """Open one database session for the current web request."""
    if "database" not in g:
        g.database = SessionLocal()
    return g.database


def close_db(error=None):
    database = g.pop("database", None)
    if database is not None:
        database.close()


def ensure_csrf_token():
    """Keep the session alive for 30 minutes of inactivity (NFR-SEC-02) and issue a CSRF token."""
    session.permanent = True
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)


def check_csrf():
    """Reject a state-changing request without the session's CSRF token (NFR-SEC-03)."""
    saved_token = session.get("csrf_token", "")
    submitted_token = request.form.get("csrf_token", "")
    if not saved_token or not secrets.compare_digest(saved_token, submitted_token):
        abort(400, description="Invalid form security token")


def get_current_customer():
    """The logged-in, active customer for this request, or None (NFR-SEC-02)."""
    if "current_customer" not in g:
        customer = None
        customer_id = session.get("customer_id")
        if customer_id is not None:
            customer = get_db().get(Customer, customer_id)
            if customer is None or not customer.is_active:
                session.pop("customer_id", None)
                customer = None
        g.current_customer = customer
    return g.current_customer


def get_active_cart():
    """The cart for this request: saved cart when logged in, session cart otherwise."""
    customer = get_current_customer()
    if customer is None:
        return SessionCart(get_db(), session)
    return PersistentCart(get_db(), customer)


def require_admin():
    """Redirect to the admin login page unless an administrator is logged in (UC-13)."""
    if "admin_id" not in session:
        flash("Please log in as an administrator.", "danger")
        return redirect(url_for("admin.login_page"), code=303)
    return None


def find_or_404(model, item_id):
    item = get_db().get(model, item_id)
    if item is None:
        abort(404)
    return item


def redirect_back(default_endpoint="catalog.index"):
    """Return to the page the form was on, but only within this site."""
    target = request.form.get("next") or request.referrer or ""
    parsed = urlparse(target)
    if target and parsed.netloc in ("", request.host) and parsed.scheme in ("", "http", "https"):
        path = parsed.path or "/"
        if path.startswith("/") and not path.startswith("//"):
            return redirect(path + (f"?{parsed.query}" if parsed.query else ""), code=303)
    return redirect(url_for(default_endpoint), code=303)
