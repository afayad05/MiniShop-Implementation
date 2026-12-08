"""Administrator order management (UC-16, UC-17, SD-07, STM-01, FR-ADM-07, FR-ADM-08).

These routes belong to the ``admin`` blueprint (CMP-01 "Admin"), so the
administrator-session guard in ``admin.py`` protects every one of them.
"""

from flask import flash, redirect, render_template, request, url_for
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from ..helpers import check_csrf, find_or_404, get_db
from ..models import Order, OrderStatusError
from .admin import bp


@bp.route("/orders")
def orders():
    """FR-ADM-07, UC-16 steps 1-3: every order, newest first."""
    rows = get_db().scalars(select(Order).order_by(Order.created_at.desc(), Order.id.desc())).all()
    return render_template("admin/orders.html", orders=rows)


@bp.route("/orders/<int:order_id>")
def order_detail(order_id):
    """FR-ADM-07, UC-16 steps 4-5; the status form is UC-17's starting point."""
    return render_template("admin/order_detail.html", order=find_or_404(Order, order_id))


@bp.route("/orders/<int:order_id>/status", methods=["POST"])
def order_status(order_id):
    """FR-ADM-08, UC-17: apply a status change if STM-01 allows it."""
    check_csrf()
    order = find_or_404(Order, order_id)
    new_status = request.form.get("status", "").strip()
    previous = order.status
    try:
        order.update_status(new_status)
        get_db().commit()
    except OrderStatusError as error:
        # UC-17 3a: rejected, previous status unchanged.
        get_db().rollback()
        flash(str(error), "danger")
    except SQLAlchemyError:
        # UC-17 4a
        get_db().rollback()
        flash("We could not save the new status. Please try again.", "danger")
    else:
        message = f"Order #{order.id} changed from {previous} to {order.status}."
        if order.status == "Cancelled":
            message += " Its items were returned to stock."
        flash(message, "success")
    return redirect(url_for("admin.order_detail", order_id=order.id), code=303)
