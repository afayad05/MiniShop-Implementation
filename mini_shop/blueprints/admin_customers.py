"""Administrator customer management (UC-15, SD-07, FR-ADM-04 to FR-ADM-06).

These routes belong to the ``admin`` blueprint (CMP-01 "Admin"), so the
administrator-session guard in ``admin.py`` protects every one of them.
"""

from flask import flash, redirect, render_template, request, url_for
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from ..helpers import check_csrf, find_or_404, get_db
from ..models import Customer, Order, normalize_email
from ..schemas import (
    ADMIN_CUSTOMER_FIELD_HINTS,
    AdminCustomerCreateForm,
    AdminCustomerEditForm,
    field_errors,
)
from .admin import bp, confirm_delete_page, confirm_page


EMAIL_TAKEN = "Another account already uses this email."


def email_in_use(email, exclude_id=None):
    existing = get_db().scalar(select(Customer).where(Customer.email == normalize_email(email)))
    return existing is not None and existing.id != exclude_id


def order_count(customer):
    return get_db().scalar(select(func.count(Order.id)).where(Order.customer_id == customer.id))


def customer_page(customer):
    return redirect(url_for("admin.customer_detail", customer_id=customer.id), code=303)


def submitted_values(password_field):
    values = {
        "name": request.form.get("name", ""),
        "email": request.form.get("email", ""),
        "shipping_address": request.form.get("shipping_address", ""),
        password_field: request.form.get(password_field, ""),
    }
    # Passwords are never sent back to the browser in a redisplayed form.
    shown = {key: value for key, value in values.items() if key != password_field}
    return values, shown


def render_customer_form(customer, form, errors, status=200):
    return (
        render_template(
            "admin/customer_form.html",
            customer=customer,
            form=form,
            errors=errors,
            order_count=order_count(customer) if customer else 0,
        ),
        status,
    )


# ---------------------------------------------------------------- list (FR-ADM-04, UC-15 steps 1-3)

@bp.route("/customers")
def customers():
    counts = dict(
        get_db().execute(
            select(Order.customer_id, func.count(Order.id))
            .where(Order.customer_id.is_not(None))
            .group_by(Order.customer_id)
        ).all()
    )
    rows = get_db().scalars(select(Customer).order_by(Customer.name, Customer.id)).all()
    return render_template("admin/customers.html", customers=rows, order_counts=counts)


# ---------------------------------------------------------------- create (FR-ADM-05, UC-15 4a)

@bp.route("/customers/new")
def customer_new_page():
    return render_customer_form(None, {}, {})


@bp.route("/customers/new", methods=["POST"])
def customer_new():
    check_csrf()
    values, shown = submitted_values("password")
    try:
        form = AdminCustomerCreateForm(**values)
    except ValidationError as error:
        return render_customer_form(None, shown, field_errors(error, ADMIN_CUSTOMER_FIELD_HINTS), 422)
    if email_in_use(form.email):
        return render_customer_form(None, shown, {"email": EMAIL_TAKEN}, 409)

    customer = Customer.create_account(form.name, form.email, form.password, form.shipping_address)
    database = get_db()
    database.add(customer)
    try:
        database.commit()
    except IntegrityError:
        database.rollback()
        return render_customer_form(None, shown, {"email": EMAIL_TAKEN}, 409)
    except SQLAlchemyError:
        database.rollback()
        flash("We could not create the account. Please try again.", "danger")
        return render_customer_form(None, shown, {}, 500)
    flash(f"Created an account for {customer.name}.", "success")
    return customer_page(customer)


# ---------------------------------------------------------------- view and edit (FR-ADM-05, UC-15 steps 4-8)

@bp.route("/customers/<int:customer_id>")
def customer_detail(customer_id):
    customer = find_or_404(Customer, customer_id)
    form = {"name": customer.name, "email": customer.email, "shipping_address": customer.shipping_address or ""}
    return render_customer_form(customer, form, {})


@bp.route("/customers/<int:customer_id>", methods=["POST"])
def customer_update(customer_id):
    check_csrf()
    customer = find_or_404(Customer, customer_id)
    values, shown = submitted_values("new_password")
    try:
        form = AdminCustomerEditForm(**values)
    except ValidationError as error:
        return render_customer_form(customer, shown, field_errors(error, ADMIN_CUSTOMER_FIELD_HINTS), 422)
    if email_in_use(form.email, exclude_id=customer.id):
        # UC-15 7a
        return render_customer_form(customer, shown, {"email": EMAIL_TAKEN}, 409)

    customer.update_profile(form.name, form.email, form.shipping_address)
    if form.new_password:
        customer.set_password(form.new_password)
    database = get_db()
    try:
        database.commit()
    except IntegrityError:
        database.rollback()
        return render_customer_form(customer, shown, {"email": EMAIL_TAKEN}, 409)
    except SQLAlchemyError:
        database.rollback()
        flash("We could not save the changes. Please try again.", "danger")
        return render_customer_form(customer, shown, {}, 500)
    message = f"Saved changes to {customer.name}."
    if form.new_password:
        message += " Their password was changed."
    flash(message, "success")
    return customer_page(customer)


# ---------------------------------------------------------------- enable / disable (FR-ADM-06, UC-15 4b, STM-02)

@bp.route("/customers/<int:customer_id>/disable")
def customer_disable_page(customer_id):
    customer = find_or_404(Customer, customer_id)
    return confirm_page(
        f"Disable {customer.name}?",
        "The account and its orders are kept, but the customer cannot log in, and is logged out "
        "if currently logged in. You can enable the account again later.",
        url_for("admin.customer_disable", customer_id=customer.id),
        "Yes, disable",
        url_for("admin.customer_detail", customer_id=customer.id),
        danger=True,
    )


@bp.route("/customers/<int:customer_id>/disable", methods=["POST"])
def customer_disable(customer_id):
    check_csrf()
    customer = find_or_404(Customer, customer_id)
    if not customer.is_active:
        flash(f"{customer.name} is already disabled.", "info")
        return customer_page(customer)
    customer.disable()
    return save_status_change(customer, f"Disabled {customer.name}. They can no longer log in.")


@bp.route("/customers/<int:customer_id>/enable")
def customer_enable_page(customer_id):
    customer = find_or_404(Customer, customer_id)
    return confirm_page(
        f"Enable {customer.name}?",
        "The customer will be able to log in again.",
        url_for("admin.customer_enable", customer_id=customer.id),
        "Yes, enable",
        url_for("admin.customer_detail", customer_id=customer.id),
    )


@bp.route("/customers/<int:customer_id>/enable", methods=["POST"])
def customer_enable(customer_id):
    check_csrf()
    customer = find_or_404(Customer, customer_id)
    if customer.is_active:
        flash(f"{customer.name} is already active.", "info")
        return customer_page(customer)
    customer.enable()
    return save_status_change(customer, f"Enabled {customer.name}. They can log in again.")


def save_status_change(customer, success_message):
    try:
        get_db().commit()
    except SQLAlchemyError:
        get_db().rollback()
        flash("We could not change the account status. Please try again.", "danger")
        return customer_page(customer)
    flash(success_message, "success")
    return customer_page(customer)


# ---------------------------------------------------------------- delete (FR-ADM-06, UC-15 4c, STM-02 DELETED)

def plural(count, noun):
    return f"{count} {noun}{'' if count == 1 else 's'}"


@bp.route("/customers/<int:customer_id>/delete")
def customer_delete_page(customer_id):
    customer = find_or_404(Customer, customer_id)
    orders = order_count(customer)
    kept = f" Their {plural(orders, 'past order')} will be kept for the store's records." if orders else ""
    return confirm_delete_page(
        f"the account for {customer.name}",
        f"The account, its saved cart and its wishlist are removed permanently.{kept}",
        url_for("admin.customer_delete", customer_id=customer.id),
        cancel_url=url_for("admin.customer_detail", customer_id=customer.id),
    )


@bp.route("/customers/<int:customer_id>/delete", methods=["POST"])
def customer_delete(customer_id):
    # PB-054 decision: ER-01 has no "deleted" flag, so DELETED (STM-02) removes the
    # row. Cart and wishlist cascade; orders keep their data with customer_id NULL.
    check_csrf()
    customer = find_or_404(Customer, customer_id)
    name, orders = customer.name, order_count(customer)
    database = get_db()
    database.delete(customer)
    try:
        database.commit()
    except SQLAlchemyError:
        database.rollback()
        flash("We could not delete the account. Please try again.", "danger")
        return customer_page(customer)
    kept = f" {plural(orders, 'past order')} {'was' if orders == 1 else 'were'} kept." if orders else ""
    flash(f"Deleted the account for {name}.{kept}", "success")
    return redirect(url_for("admin.customers"), code=303)
