"""Checkout & Orders blueprint: checkout, confirmation, order history and details.

UC-04 (SD-05), UC-10, UC-11.
"""

import secrets

from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for
from pydantic import ValidationError
from sqlalchemy import select

from ..checkout import CheckoutError, StockError, place_order
from ..helpers import check_csrf, find_or_404, get_active_cart, get_current_customer, get_db, require_customer
from ..models import Order
from ..schemas import CHECKOUT_FIELD_HINTS, CheckoutForm, field_errors


bp = Blueprint("checkout", __name__)

CHECKOUT_TOKEN_KEY = "checkout_token"
PLACED_ORDERS_KEY = "placed_order_ids"
MAX_REMEMBERED_ORDERS = 20


def back_to_cart():
    return redirect(url_for("cart.view_cart"), code=303)


def checkout_defaults():
    customer = get_current_customer()
    if customer is None:
        return {}
    return {
        "name": customer.name,
        "email": customer.email,
        "address": customer.shipping_address or "",
    }


def render_checkout(lines, total, form, errors, status=200):
    token = session.get(CHECKOUT_TOKEN_KEY)
    if not token:
        token = session[CHECKOUT_TOKEN_KEY] = secrets.token_urlsafe(32)
    return (
        render_template(
            "checkout.html",
            rows=lines,
            total=total,
            form=form,
            errors=errors,
            submission_token=token,
        ),
        status,
    )


def remember_order(order):
    placed = [order_id for order_id in session.get(PLACED_ORDERS_KEY, []) if order_id != order.id]
    session[PLACED_ORDERS_KEY] = (placed + [order.id])[-MAX_REMEMBERED_ORDERS:]


@bp.route("/checkout")
def checkout_page():
    cart = get_active_cart()
    lines = cart.lines()
    if not lines:
        flash("Your cart is empty.", "danger")
        return back_to_cart()
    if any(line.problem for line in lines):
        flash("Some items in your cart need attention before you can check out.", "danger")
        return back_to_cart()
    return render_checkout(lines, cart.total(lines), checkout_defaults(), {})


@bp.route("/checkout", methods=["POST"])
def submit_checkout():
    check_csrf()
    # The checkout page issues one token per checkout attempt and echoes it in a
    # hidden field. A client that omits the field uses the token issued to its
    # session, so a single attempt can still create at most one order.
    token = request.form.get("submission_token", "") or session.get(CHECKOUT_TOKEN_KEY, "")
    database = get_db()

    # A repeated submission of a form that already created an order shows that
    # order instead of creating another one (FR-ORD-06, UC-04 5a).
    if token:
        existing = database.scalar(select(Order).where(Order.submission_token == token))
        if existing is not None and existing.id in session.get(PLACED_ORDERS_KEY, []):
            return redirect(url_for("checkout.order_confirmation", order_id=existing.id), code=303)

    cart = get_active_cart()
    lines = cart.lines()
    if not lines:
        flash("Your cart is empty.", "danger")
        return back_to_cart()
    total = cart.total(lines)

    values = {
        "name": request.form.get("name", ""),
        "email": request.form.get("email", ""),
        "address": request.form.get("address", ""),
    }
    try:
        form = CheckoutForm(**values)
    except ValidationError as error:
        return render_checkout(lines, total, values, field_errors(error, CHECKOUT_FIELD_HINTS), 422)

    expected_token = session.get(CHECKOUT_TOKEN_KEY, "")
    if not token or not expected_token or not secrets.compare_digest(token, expected_token):
        session.pop(CHECKOUT_TOKEN_KEY, None)
        flash("Your checkout form was out of date. Please review your order and submit again.", "warning")
        return redirect(url_for("checkout.checkout_page"), code=303)

    try:
        order, _created = place_order(database, cart, form, token, get_current_customer())
    except StockError as error:
        for message in error.messages:
            flash(message, "danger")
        flash("Your cart has not changed. Update it and try again.", "warning")
        return back_to_cart()
    except CheckoutError as error:
        flash(str(error), "danger")
        return render_checkout(cart.lines(), cart.total(), values, {})

    session.pop(CHECKOUT_TOKEN_KEY, None)
    remember_order(order)
    return redirect(url_for("checkout.order_confirmation", order_id=order.id), code=303)


@bp.route("/orders/<int:order_id>/confirmation")
def order_confirmation(order_id):
    order = find_or_404(Order, order_id)
    customer = get_current_customer()
    placed_here = order.id in session.get(PLACED_ORDERS_KEY, [])
    owned = customer is not None and order.customer_id == customer.id
    if not (placed_here or owned):
        abort(404)
    return render_template("confirmation.html", order=order)


# ---------------------------------------------------------------- order history and details (UC-10, UC-11)

@bp.route("/orders")
def order_history():
    """FR-ORD-07: the logged-in customer's orders, newest first."""
    login_redirect = require_customer()
    if login_redirect:
        return login_redirect
    orders = get_db().scalars(
        select(Order)
        .where(Order.customer_id == get_current_customer().id)
        .order_by(Order.created_at.desc(), Order.id.desc())
    ).all()
    return render_template("orders/history.html", orders=orders)


@bp.route("/orders/<int:order_id>")
def order_detail(order_id):
    """FR-ORD-08: one order, only if it belongs to the logged-in customer (UC-11 step 2)."""
    login_redirect = require_customer()
    if login_redirect:
        return login_redirect
    order = get_db().get(Order, order_id)
    if order is None or order.customer_id != get_current_customer().id:
        # UC-11 2a: another customer's order (for example an edited URL) shows
        # nothing, and looks the same as an order that does not exist.
        abort(404)
    return render_template("orders/detail.html", order=order)
