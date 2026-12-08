"""Customer accounts: registration, login, guest-cart merge, logout, profile.

FR-ACC-01 to FR-ACC-05, FR-CRT-05, FR-CRT-06, NFR-SEC-01 to NFR-SEC-03;
UC-05 to UC-09 including their alternative flows.
"""

from datetime import timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError

import mini_shop.blueprints.account as account_module
import mini_shop.main as main_module
from mini_shop.cart import PersistentCart
from mini_shop.models import Category, Customer, Product
from mini_shop.schemas import RegistrationForm
from conftest import csrf_from, field_from


PASSWORD = "correct-horse-1"


# ---------------------------------------------------------------- helpers

def create_customer(database_factory, email="cara@example.edu", name="Cara Customer", active=True, address=None):
    with database_factory() as database:
        customer = Customer.create_account(name, email, PASSWORD, address)
        customer.is_active = active
        database.add(customer)
        database.commit()
        return customer.id


def register(client, **overrides):
    csrf = csrf_from(client.get("/register"))
    data = {"csrf_token": csrf, "name": "Cara Customer", "email": "cara@example.edu",
            "password": PASSWORD, "confirm_password": PASSWORD, **overrides}
    return client.post("/register", data=data)


def login(client, email="cara@example.edu", password=PASSWORD, next_path=None):
    page = client.get("/login", query_string={"next": next_path} if next_path else None)
    data = {"csrf_token": csrf_from(page), "email": email, "password": password}
    if next_path:
        # The login page carries the requested page through in a hidden field.
        data["next"] = field_from(page, "next")
    return client.post("/login", data=data)


def logged_in_customer_id(client):
    with client.session_transaction() as flask_session:
        return flask_session.get("customer_id")


def add_to_cart(client, product_id, quantity=1):
    csrf = csrf_from(client.get("/"))
    client.post(f"/cart/items/{product_id}", data={"csrf_token": csrf, "quantity": str(quantity)})


def saved_cart(database_factory, customer_id):
    with database_factory() as database:
        cart = PersistentCart(database, database.get(Customer, customer_id))
        return {line.product.name: line.quantity for line in cart.lines()}


def customer_count(database_factory):
    with database_factory() as database:
        return database.scalar(select(func.count(Customer.id)))


# ---------------------------------------------------------------- unit tests

def test_create_account_hashes_password_and_normalizes_email():
    """NFR-SEC-01, CD-01 Customer.create_account"""
    customer = Customer.create_account("Cara", "  Cara@Example.EDU ", PASSWORD)
    assert customer.email == "cara@example.edu"
    assert PASSWORD not in customer.password_hash
    assert customer.password_hash.startswith("$argon2")
    assert customer.check_password(PASSWORD) and not customer.check_password("wrong-password")


def test_two_accounts_with_same_password_get_different_hashes():
    """NFR-SEC-01: salted hashes."""
    first = Customer.create_account("A", "a@example.edu", PASSWORD)
    second = Customer.create_account("B", "b@example.edu", PASSWORD)
    assert first.password_hash != second.password_hash


def test_registration_form_requires_matching_passwords():
    """UC-05 step 4"""
    with pytest.raises(ValueError, match="Passwords do not match"):
        RegistrationForm(name="Cara", email="c@example.edu", password=PASSWORD, confirm_password="different-1")


def test_enable_and_disable_follow_stm02():
    customer = Customer.create_account("Cara", "c@example.edu", PASSWORD)
    customer.is_active = True
    customer.disable()
    assert customer.is_active is False
    customer.enable()
    assert customer.is_active is True


# ---------------------------------------------------------------- registration (UC-05)

def test_registration_creates_account_and_goes_to_login(client, database_factory):
    """FR-ACC-01, UC-05 steps 1-7"""
    response = register(client, email="New.Person@Example.edu")
    assert response.status_code == 303 and response.headers["location"] == "/login"
    assert "Your account was created. Log in to continue." in client.get("/login").get_data(as_text=True)
    assert logged_in_customer_id(client) is None
    with database_factory() as database:
        customer = database.scalar(select(Customer))
        assert customer.email == "new.person@example.edu"
        assert customer.is_active and customer.check_password(PASSWORD)


def test_registration_rejects_mismatched_passwords(client, database_factory):
    """UC-05 4a"""
    response = register(client, confirm_password="something-else")
    html = response.get_data(as_text=True)
    assert response.status_code == 422
    assert "Re-enter the same password." in html
    assert 'value="Cara Customer"' in html
    assert PASSWORD not in html
    assert customer_count(database_factory) == 0


@pytest.mark.parametrize("field, value, hint", [
    ("name", "", "Enter your name"),
    ("email", "not-an-email", "Enter a valid email address"),
    ("password", "short", "Use at least 8 characters."),
])
def test_registration_rejects_invalid_fields(client, database_factory, field, value, hint):
    """UC-05 4a, FR-UX-01"""
    overrides = {field: value}
    if field == "password":
        overrides["confirm_password"] = value
    response = register(client, **overrides)
    assert response.status_code == 422
    assert hint in response.get_data(as_text=True)
    assert customer_count(database_factory) == 0


def test_registration_with_existing_email_offers_login(client, database_factory):
    """UC-05 5a: the check ignores capitalization."""
    create_customer(database_factory)
    response = register(client, email="CARA@example.edu")
    html = response.get_data(as_text=True)
    assert response.status_code == 409
    assert "An account with this email already exists." in html
    assert "Log in to that account instead" in html
    assert customer_count(database_factory) == 1


def test_registration_without_csrf_is_rejected(client, database_factory):
    """NFR-SEC-03"""
    response = client.post("/register", data={"name": "Cara", "email": "c@example.edu",
                                              "password": PASSWORD, "confirm_password": PASSWORD})
    assert response.status_code == 400
    assert customer_count(database_factory) == 0


# ---------------------------------------------------------------- login (UC-06)

def test_login_starts_customer_session(client, database_factory):
    """FR-ACC-02, UC-06 steps 1-8"""
    customer_id = create_customer(database_factory)
    response = login(client, email="Cara@Example.edu")
    assert response.status_code == 303 and response.headers["location"] == "/"
    assert logged_in_customer_id(client) == customer_id
    html = client.get("/").get_data(as_text=True)
    assert "Welcome back, Cara." in html
    assert "Hi, Cara" in html and "Log out" in html


@pytest.mark.parametrize("email, password", [
    ("cara@example.edu", "wrong-password"),
    ("nobody@example.edu", PASSWORD),
])
def test_wrong_credentials_get_one_general_message(client, database_factory, email, password):
    """UC-06 5a: the same message whether the email or the password is wrong."""
    create_customer(database_factory)
    response = login(client, email=email, password=password)
    assert response.status_code == 401
    assert "Incorrect email or password." in response.get_data(as_text=True)
    assert logged_in_customer_id(client) is None


def test_disabled_account_cannot_log_in(client, database_factory):
    """UC-06 5b, STM-02 DISABLED"""
    create_customer(database_factory, active=False)
    response = login(client)
    assert response.status_code == 403
    assert "This account has been disabled." in response.get_data(as_text=True)
    assert logged_in_customer_id(client) is None


def test_disabled_message_needs_the_correct_password(client, database_factory):
    """The disabled notice is not a way to learn which emails exist."""
    create_customer(database_factory, active=False)
    response = login(client, password="wrong-password")
    assert "Incorrect email or password." in response.get_data(as_text=True)


def test_incomplete_login_gets_validation_feedback(client):
    """UC-06 4a"""
    response = login(client, email="", password="")
    assert response.status_code == 422
    assert "Enter the email address you registered with." in response.get_data(as_text=True)


def test_login_returns_to_the_requested_page(client, database_factory):
    """UC-09 2a: a guest who opens My Profile is sent to login and then back."""
    create_customer(database_factory)
    first = client.get("/profile")
    assert first.headers["location"] == "/login?next=/profile"
    response = login(client, next_path="/profile")
    assert response.headers["location"] == "/profile"


@pytest.mark.parametrize("target", ["https://evil.example/phish", "//evil.example", "/\\evil.example"])
def test_login_never_redirects_to_another_site(client, database_factory, target):
    """Open-redirect protection for the next parameter."""
    create_customer(database_factory)
    page = client.get("/login", query_string={"next": target})
    data = {"csrf_token": csrf_from(page), "email": "cara@example.edu", "password": PASSWORD, "next": target}
    response = client.post("/login", data=data)
    assert response.headers["location"] == "/"


def test_login_gets_a_fresh_csrf_token(client, database_factory):
    """A token issued before login is not valid after it."""
    create_customer(database_factory)
    before = csrf_from(client.get("/login"))
    login(client)
    assert csrf_from(client.get("/")) != before


# ---------------------------------------------------------------- guest-cart merge (UC-07)

def test_guest_cart_moves_into_saved_cart_on_login(client, database_factory):
    """FR-CRT-06, UC-07 main scenario"""
    customer_id = create_customer(database_factory)
    add_to_cart(client, 1, 2)
    login(client)
    assert saved_cart(database_factory, customer_id) == {"Test Product": 2}
    html = client.get("/cart").get_data(as_text=True)
    assert "Items from your guest cart were added to your saved cart." in html
    assert "Your cart is saved to your account." in html
    with client.session_transaction() as flask_session:
        assert "cart" not in flask_session


def test_merge_caps_at_stock_and_names_skipped_items(client, database_factory):
    """UC-07 2a and 3a"""
    customer_id = create_customer(database_factory)
    with database_factory() as database:
        sold_out = Product(name="Gone Soon", description="", price="2.00", stock_quantity=1,
                           category=database.get(Category, 1))
        database.add(sold_out)
        database.flush()
        PersistentCart(database, database.get(Customer, customer_id)).add_item(database.get(Product, 1), 4)
        database.commit()
        sold_out_id = sold_out.id
    add_to_cart(client, 1, 3)          # 4 saved + 3 guest > 5 in stock
    add_to_cart(client, sold_out_id, 1)
    with database_factory() as database:
        database.get(Product, sold_out_id).stock_quantity = 0
        database.commit()

    login(client)
    html = client.get("/cart").get_data(as_text=True)
    assert "Quantity lowered to the stock available for: Test Product." in html
    assert "No longer available, so not added: Gone Soon." in html
    assert saved_cart(database_factory, customer_id) == {"Test Product": 5}


def test_failed_merge_keeps_the_guest_cart(client, database_factory, monkeypatch):
    """UC-07 4a, SD-04 "Save fails": rollback and keep the session cart."""
    customer_id = create_customer(database_factory)
    add_to_cart(client, 1, 2)

    def failing_merge(*args, **kwargs):
        raise SQLAlchemyError("simulated failure")

    monkeypatch.setattr(account_module, "merge_guest_cart", failing_merge)
    login(client)
    html = client.get("/").get_data(as_text=True)
    assert "We could not move the items from your guest cart" in html
    assert saved_cart(database_factory, customer_id) == {}
    with client.session_transaction() as flask_session:
        assert flask_session["cart"] == {"1": 2}


def test_saved_cart_persists_across_logout_and_login(client, database_factory):
    """FR-CRT-05: the cart is in the database, not the browser session."""
    create_customer(database_factory)
    login(client)
    add_to_cart(client, 1, 3)
    client.post("/logout", data={"csrf_token": csrf_from(client.get("/"))})
    assert "Your cart is empty." in client.get("/cart").get_data(as_text=True)
    login(client)
    assert "Total: <strong>$30.00</strong>" in client.get("/cart").get_data(as_text=True)


# ---------------------------------------------------------------- logout and session expiry (UC-08, NFR-SEC-02)

def test_logout_ends_the_customer_session(client, database_factory):
    """FR-ACC-03, UC-08"""
    create_customer(database_factory)
    login(client)
    response = client.post("/logout", data={"csrf_token": csrf_from(client.get("/"))}, follow_redirects=True)
    html = response.get_data(as_text=True)
    assert "You have been logged out." in html and "Log in" in html
    assert logged_in_customer_id(client) is None
    assert client.get("/profile").status_code == 303


def test_logout_requires_csrf(client, database_factory):
    """NFR-SEC-03: a cross-site page cannot log a customer out."""
    create_customer(database_factory)
    login(client)
    assert client.post("/logout").status_code == 400
    assert logged_in_customer_id(client) is not None


def test_sessions_expire_after_30_minutes_of_inactivity(client, database_factory, monkeypatch):
    """NFR-SEC-02, UC-08 1a: the configured lifetime, and an expired session is not accepted."""
    assert main_module.app.config["PERMANENT_SESSION_LIFETIME"] == timedelta(minutes=30)
    create_customer(database_factory)
    login(client)
    assert client.get("/profile").status_code == 200
    # Treat the session cookie as older than the lifetime.
    monkeypatch.setitem(main_module.app.config, "PERMANENT_SESSION_LIFETIME", timedelta(seconds=-1))
    response = client.get("/profile")
    assert response.status_code == 303 and response.headers["location"].startswith("/login")


def test_customer_disabled_while_logged_in_is_logged_out(client, database_factory):
    """STM-02: disabling takes effect on the customer's next request."""
    customer_id = create_customer(database_factory)
    login(client)
    with database_factory() as database:
        database.get(Customer, customer_id).disable()
        database.commit()
    assert client.get("/profile").status_code == 303
    assert logged_in_customer_id(client) is None


# ---------------------------------------------------------------- profile (UC-09)

def test_profile_shows_customer_details(client, database_factory):
    """FR-ACC-04, UC-09 steps 1-2"""
    create_customer(database_factory, address="12 Campus Drive, Dearborn")
    login(client)
    html = client.get("/profile").get_data(as_text=True)
    assert "Cara Customer" in html and "cara@example.edu" in html and "12 Campus Drive" in html


def edit_profile(client, **values):
    csrf = csrf_from(client.get("/profile/edit"))
    data = {"csrf_token": csrf, "name": "Cara Customer", "email": "cara@example.edu", "shipping_address": ""}
    data.update(values)
    return client.post("/profile/edit", data=data)


def test_profile_update_is_saved_and_used_at_checkout(client, database_factory):
    """FR-ACC-05, UC-09 steps 3-8; the saved address pre-fills checkout."""
    customer_id = create_customer(database_factory)
    login(client)
    response = edit_profile(client, name="Cara Q. Customer", shipping_address="99 New Street, Ann Arbor")
    assert response.headers["location"] == "/profile"
    assert "Your profile was updated." in client.get("/profile").get_data(as_text=True)
    with database_factory() as database:
        customer = database.get(Customer, customer_id)
        assert (customer.name, customer.shipping_address) == ("Cara Q. Customer", "99 New Street, Ann Arbor")
    add_to_cart(client, 1)
    checkout = client.get("/checkout").get_data(as_text=True)
    assert "99 New Street, Ann Arbor" in checkout and 'value="Cara Q. Customer"' in checkout


def test_invalid_profile_changes_are_rejected_and_kept_in_the_form(client, database_factory):
    """UC-09 6a: nothing is overwritten."""
    customer_id = create_customer(database_factory)
    login(client)
    response = edit_profile(client, name="X", email="bad", shipping_address="short")
    html = response.get_data(as_text=True)
    assert response.status_code == 422
    assert "Enter your name" in html and "Enter a valid email address" in html and "full shipping address" in html
    assert 'value="X"' in html
    with database_factory() as database:
        assert database.get(Customer, customer_id).name == "Cara Customer"


def test_profile_email_cannot_belong_to_another_account(client, database_factory):
    """UC-09 6b"""
    create_customer(database_factory, email="other@example.edu", name="Other Person")
    customer_id = create_customer(database_factory)
    login(client)
    response = edit_profile(client, email="Other@example.edu")
    assert response.status_code == 409
    assert "An account with this email already exists." in response.get_data(as_text=True)
    with database_factory() as database:
        assert database.get(Customer, customer_id).email == "cara@example.edu"


def test_keeping_your_own_email_is_allowed(client, database_factory):
    create_customer(database_factory)
    login(client)
    assert edit_profile(client, name="Cara Renamed").headers["location"] == "/profile"


def test_profile_edit_requires_login(client, database_factory):
    """UC-09 precondition"""
    response = client.post("/profile/edit", data={"name": "Hacker"})
    assert response.status_code == 303 and response.headers["location"].startswith("/login")
