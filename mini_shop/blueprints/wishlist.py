"""Wishlist blueprint: add, view and remove saved products (UC-12, SD-06, FR-WSH-01 to FR-WSH-03)."""

from flask import Blueprint, flash, redirect, render_template, request, url_for
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from ..helpers import check_csrf, get_current_customer, get_db, redirect_back, require_customer
from ..models import Product, Wishlist, WishlistError


bp = Blueprint("wishlist", __name__, url_prefix="/wishlist")


def customer_wishlist(create=False):
    """The logged-in customer's wishlist (SD-06 "Load customer's wishlist")."""
    customer = get_current_customer()
    wishlist = get_db().scalar(select(Wishlist).where(Wishlist.customer_id == customer.id))
    if wishlist is None and create:
        wishlist = Wishlist(customer_id=customer.id)
        get_db().add(wishlist)
    return wishlist


def posted_product_id():
    raw = request.form.get("product_id", "").strip()
    return int(raw) if raw.isdigit() else None


@bp.route("")
def view_wishlist():
    """FR-WSH-03, UC-12 steps 4-5."""
    login_redirect = require_customer()
    if login_redirect:
        return login_redirect
    wishlist = customer_wishlist()
    return render_template("wishlist.html", items=wishlist.items if wishlist else [])


@bp.route("/add", methods=["POST"])
def add():
    """FR-WSH-01, UC-12 steps 1-3. A guest is sent to log in and back to the product (1a)."""
    login_redirect = require_customer()
    if login_redirect:
        return login_redirect
    check_csrf()
    product_id = posted_product_id()
    product = get_db().get(Product, product_id) if product_id else None

    wishlist = customer_wishlist(create=True)
    if product is not None and wishlist.contains(product):
        # UC-12 2a: not an error, just tell the customer.
        flash(f"{product.name} is already on your wishlist.", "info")
        return redirect_back()
    try:
        wishlist.add_product(product)
        get_db().commit()
    except WishlistError as error:
        get_db().rollback()
        flash(str(error), "danger")
        return redirect_back()
    except SQLAlchemyError:
        get_db().rollback()
        flash("We could not update your wishlist. Please try again.", "danger")
        return redirect_back()
    flash(f"Saved {product.name} to your wishlist.", "success")
    return redirect_back()


@bp.route("/remove", methods=["POST"])
def remove():
    """FR-WSH-02, UC-12 steps 6-7."""
    login_redirect = require_customer()
    if login_redirect:
        return login_redirect
    check_csrf()
    product_id = posted_product_id()
    wishlist = customer_wishlist()
    try:
        removed = bool(wishlist and product_id and wishlist.remove_product(product_id))
        get_db().commit()
    except SQLAlchemyError:
        get_db().rollback()
        flash("We could not update your wishlist. Please try again.", "danger")
        return redirect(url_for("wishlist.view_wishlist"), code=303)
    if removed:
        flash("Removed from your wishlist.", "success")
    else:
        flash("That product was not on your wishlist.", "warning")
    return redirect(url_for("wishlist.view_wishlist"), code=303)
