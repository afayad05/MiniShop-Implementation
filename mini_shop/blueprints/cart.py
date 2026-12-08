"""Cart blueprint: add, view, update quantity, remove (UC-03, FR-CRT-01 to FR-CRT-05)."""

from flask import Blueprint, flash, redirect, render_template, request, url_for
from sqlalchemy.exc import SQLAlchemyError

from ..cart import CartError, parse_quantity
from ..helpers import check_csrf, find_or_404, get_active_cart, get_db, redirect_back
from ..models import Product


bp = Blueprint("cart", __name__, url_prefix="/cart")


def back_to_cart():
    return redirect(url_for("cart.view_cart"), code=303)


@bp.route("")
def view_cart():
    cart = get_active_cart()
    lines = cart.lines()
    return render_template(
        "cart.html",
        rows=lines,
        total=cart.total(lines),
        has_problems=any(line.problem for line in lines),
        is_persistent=cart.is_persistent,
    )


@bp.route("/items/<int:product_id>", methods=["POST"])
def add_item(product_id):
    check_csrf()
    product = get_db().get(Product, product_id)
    try:
        quantity = parse_quantity(request.form.get("quantity", "1"))
        get_active_cart().add_item(product, quantity)
        get_db().commit()
    except CartError as error:
        get_db().rollback()
        flash(str(error), "danger")
        return redirect_back()
    except SQLAlchemyError:
        get_db().rollback()
        flash("We could not update your cart. Please try again.", "danger")
        return redirect_back()
    label = f"{quantity} × {product.name}" if quantity > 1 else product.name
    flash(f"Added {label} to your cart.", "success")
    return redirect_back()


@bp.route("/items/<int:product_id>/quantity", methods=["POST"])
def update_quantity(product_id):
    check_csrf()
    product = find_or_404(Product, product_id)
    try:
        quantity = parse_quantity(request.form.get("quantity", ""))
        new_quantity = get_active_cart().set_quantity(product, quantity)
        get_db().commit()
    except CartError as error:
        get_db().rollback()
        flash(f"{product.name}: {error}", "danger")
        return back_to_cart()
    except SQLAlchemyError:
        get_db().rollback()
        flash("We could not update your cart. Please try again.", "danger")
        return back_to_cart()
    if new_quantity == 0:
        flash(f"Removed {product.name} from your cart.", "success")
    else:
        flash(f"Updated {product.name} to {new_quantity}.", "success")
    return back_to_cart()


@bp.route("/items/<int:product_id>/remove", methods=["POST"])
def remove_item(product_id):
    check_csrf()
    try:
        removed = get_active_cart().remove_item(product_id)
        get_db().commit()
    except SQLAlchemyError:
        get_db().rollback()
        flash("We could not update your cart. Please try again.", "danger")
        return back_to_cart()
    if removed:
        flash("Item removed from the cart.", "success")
    else:
        flash("That item was not in your cart.", "warning")
    return back_to_cart()
