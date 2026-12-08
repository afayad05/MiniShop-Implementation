"""Account blueprint: register, log in (with guest-cart merge), log out, profile.

UC-05, UC-06, UC-07, UC-08, UC-09; sequence diagrams SD-01, SD-02 and SD-04.
"""

from flask import Blueprint, flash, redirect, render_template, request, session, url_for
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from ..cart import SESSION_CART_KEY, merge_guest_cart
from ..helpers import (
    check_csrf,
    get_current_customer,
    get_db,
    require_customer,
    safe_next_path,
    start_customer_session,
)
from ..models import Customer, normalize_email
from ..schemas import (
    LOGIN_FIELD_HINTS,
    PROFILE_FIELD_HINTS,
    REGISTRATION_FIELD_HINTS,
    LoginForm,
    ProfileForm,
    RegistrationForm,
    field_errors,
)


bp = Blueprint("account", __name__)

EMAIL_TAKEN = "An account with this email already exists."


def find_customer_by_email(email):
    return get_db().scalar(select(Customer).where(Customer.email == normalize_email(email)))


def email_taken_by_another(email, customer_id=None):
    existing = find_customer_by_email(email)
    return existing is not None and existing.id != customer_id


# ---------------------------------------------------------------- registration (UC-05, SD-01)

def render_register(form, errors, status=200):
    return render_template("account/register.html", form=form, errors=errors), status


@bp.route("/register")
def register_page():
    if get_current_customer() is not None:
        flash("You are already logged in.", "info")
        return redirect(url_for("account.profile"), code=303)
    return render_register({}, {})


@bp.route("/register", methods=["POST"])
def register():
    check_csrf()
    values = {
        "name": request.form.get("name", ""),
        "email": request.form.get("email", ""),
        "password": request.form.get("password", ""),
        "confirm_password": request.form.get("confirm_password", ""),
    }
    # Passwords are never sent back to the browser in a redisplayed form.
    shown = {key: values[key] for key in ("name", "email")}
    try:
        form = RegistrationForm(**values)
    except ValidationError as error:
        return render_register(shown, field_errors(error, REGISTRATION_FIELD_HINTS), 422)

    if find_customer_by_email(form.email) is not None:
        return render_register(shown, {"email": EMAIL_TAKEN, "email_taken": True}, 409)

    database = get_db()
    database.add(Customer.create_account(form.name, form.email, form.password))
    try:
        database.commit()
    except IntegrityError:
        # Another registration with the same email won the race (UC-05 5a).
        database.rollback()
        return render_register(shown, {"email": EMAIL_TAKEN, "email_taken": True}, 409)
    except SQLAlchemyError:
        database.rollback()
        flash("We could not create your account. Please try again.", "danger")
        return render_register(shown, {}, 500)

    flash("Your account was created. Log in to continue.", "success")
    return redirect(url_for("account.login_page"), code=303)


# ---------------------------------------------------------------- login and guest-cart merge (UC-06, UC-07, SD-02, SD-04)

def render_login(form, errors, next_path, error_message=None, status=200):
    return (
        render_template(
            "account/login.html",
            form=form,
            errors=errors,
            next_path=next_path or "",
            error_message=error_message,
        ),
        status,
    )


@bp.route("/login")
def login_page():
    next_path = safe_next_path(request.args.get("next"))
    if get_current_customer() is not None:
        return redirect(next_path or url_for("catalog.index"), code=303)
    return render_login({}, {}, next_path)


@bp.route("/login", methods=["POST"])
def login():
    check_csrf()
    next_path = safe_next_path(request.form.get("next"))
    values = {"email": request.form.get("email", ""), "password": request.form.get("password", "")}
    shown = {"email": values["email"]}
    try:
        form = LoginForm(**values)
    except ValidationError as error:
        return render_login(shown, field_errors(error, LOGIN_FIELD_HINTS), next_path, status=422)

    customer = find_customer_by_email(form.email)
    if customer is None or not customer.check_password(form.password):
        # One message for both cases, so the form does not reveal which emails exist (UC-06 5a).
        return render_login(shown, {}, next_path, "Incorrect email or password.", 401)
    if not customer.is_active:
        # Shown only after the correct password, as in SD-02 (UC-06 5b, STM-02 DISABLED).
        return render_login(
            shown, {}, next_path,
            "This account has been disabled. Contact the store if you think this is a mistake.", 403,
        )

    guest_items = start_customer_session(customer)
    flash(f"Welcome back, {customer.name.split()[0]}.", "success")
    if guest_items:
        merge_guest_items(customer, guest_items)
    return redirect(next_path or url_for("catalog.index"), code=303)


def merge_guest_items(customer, guest_items):
    """UC-07: move the guest cart into the saved cart; keep it if saving fails (SD-04)."""
    database = get_db()
    try:
        result = merge_guest_cart(database, guest_items, customer)
        database.commit()
    except SQLAlchemyError:
        database.rollback()
        session[SESSION_CART_KEY] = guest_items
        flash(
            "We could not move the items from your guest cart into your account. "
            "They have been kept; log out and log in again to retry.",
            "danger",
        )
        return
    if result.added or result.capped:
        flash("Items from your guest cart were added to your saved cart.", "success")
    if result.capped:
        flash(f"Quantity lowered to the stock available for: {', '.join(result.capped)}.", "warning")
    if result.skipped:
        flash(f"No longer available, so not added: {', '.join(result.skipped)}.", "warning")


# ---------------------------------------------------------------- logout (UC-08)

@bp.route("/logout", methods=["POST"])
def logout():
    check_csrf()
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("catalog.index"), code=303)


# ---------------------------------------------------------------- profile (UC-09)

@bp.route("/profile")
def profile():
    login_redirect = require_customer()
    if login_redirect:
        return login_redirect
    return render_template("account/profile.html", customer=get_current_customer())


def profile_values(customer):
    return {
        "name": customer.name,
        "email": customer.email,
        "shipping_address": customer.shipping_address or "",
    }


def render_profile_edit(form, errors, status=200):
    return render_template("account/profile_edit.html", form=form, errors=errors), status


@bp.route("/profile/edit")
def profile_edit_page():
    login_redirect = require_customer()
    if login_redirect:
        return login_redirect
    return render_profile_edit(profile_values(get_current_customer()), {})


@bp.route("/profile/edit", methods=["POST"])
def profile_edit():
    login_redirect = require_customer()
    if login_redirect:
        return login_redirect
    check_csrf()
    customer = get_current_customer()
    values = {
        "name": request.form.get("name", ""),
        "email": request.form.get("email", ""),
        "shipping_address": request.form.get("shipping_address", ""),
    }
    try:
        form = ProfileForm(**values)
    except ValidationError as error:
        return render_profile_edit(values, field_errors(error, PROFILE_FIELD_HINTS), 422)

    if email_taken_by_another(form.email, customer.id):
        return render_profile_edit(values, {"email": EMAIL_TAKEN}, 409)

    database = get_db()
    customer.update_profile(form.name, form.email, form.shipping_address)
    try:
        database.commit()
    except IntegrityError:
        database.rollback()
        return render_profile_edit(values, {"email": EMAIL_TAKEN}, 409)
    except SQLAlchemyError:
        database.rollback()
        flash("We could not save your profile. Please try again.", "danger")
        return render_profile_edit(values, {}, 500)

    flash("Your profile was updated.", "success")
    return redirect(url_for("account.profile"), code=303)
