"""Administrator customer management (FR-ADM-04 to FR-ADM-06, UC-15, SD-07, STM-02)."""

import pytest
from sqlalchemy import func, select

from mini_shop.cart import PersistentCart
from mini_shop.models import Cart, CartItem, Customer, Order, OrderItem, Product, Wishlist, WishlistItem
from conftest import csrf_from


PASSWORD = "correct-horse-1"


def create_customer(database_factory, email="cara@example.edu", name="Cara Customer", active=True):
    with database_factory() as database:
        customer = Customer.create_account(name, email, PASSWORD, "12 Campus Drive, Dearborn")
        customer.is_active = active
        database.add(customer)
        database.commit()
        return customer.id


def admin_login(client):
    csrf = csrf_from(client.get("/admin/login"))
    client.post("/admin/login", data={"csrf_token": csrf, "username": "admin", "password": "test-password"})


def customer_login(client, email="cara@example.edu", password=PASSWORD):
    csrf = csrf_from(client.get("/login"))
    return client.post("/login", data={"csrf_token": csrf, "email": email, "password": password})


def confirm(client, url):
    """Open the confirmation page, then submit it (UF-02 'Confirm Action?')."""
    page = client.get(url)
    assert page.status_code == 200
    return client.post(url, data={"csrf_token": csrf_from(page)}, follow_redirects=True)


def get_customer(database_factory, customer_id):
    with database_factory() as database:
        return database.get(Customer, customer_id)


# ---------------------------------------------------------------- list (FR-ADM-04)

def test_list_shows_every_customer_with_status_and_orders(client, database_factory):
    """FR-ADM-04, UC-15 steps 1-3"""
    cara = create_customer(database_factory)
    create_customer(database_factory, "dev@example.edu", "Dev Disabled", active=False)
    with database_factory() as database:
        database.add(Order(customer_id=cara, customer_name="Cara", email="cara@example.edu",
                           shipping_address="12 Campus Drive", total="5.00", submission_token="t1"))
        database.commit()
    admin_login(client)
    html = client.get("/admin/customers").get_data(as_text=True)
    assert "Cara Customer" in html and "cara@example.edu" in html
    assert "Dev Disabled" in html and html.count('data-testid="disabled"') == 1
    assert f'href="/admin/customers/{cara}"' in html


def test_empty_customer_list(client):
    admin_login(client)
    assert "No customer accounts yet." in client.get("/admin/customers").get_data(as_text=True)


# ---------------------------------------------------------------- create (FR-ADM-05, UC-15 4a)

def create_form(client, **overrides):
    csrf = csrf_from(client.get("/admin/customers/new"))
    data = {"csrf_token": csrf, "name": "Nia New", "email": "Nia@Example.edu",
            "shipping_address": "", "password": PASSWORD, **overrides}
    return client.post("/admin/customers/new", data=data)


def test_admin_creates_an_account_the_customer_can_use(client, database_factory):
    """UC-15 4a1-4a2: validated, password hashed, and the customer can log in."""
    admin_login(client)
    response = create_form(client)
    assert response.status_code == 303
    with database_factory() as database:
        customer = database.scalar(select(Customer).where(Customer.email == "nia@example.edu"))
        assert customer is not None and customer.is_active
        assert PASSWORD not in customer.password_hash
    assert response.headers["location"] == f"/admin/customers/{customer.id}"
    assert "Created an account for Nia New." in client.get(response.headers["location"]).get_data(as_text=True)

    client.post("/admin/logout", data={"csrf_token": csrf_from(client.get("/"))})
    assert customer_login(client, "nia@example.edu").status_code == 303


@pytest.mark.parametrize("overrides, hint", [
    ({"name": "N"}, "Enter the customer&#39;s name"),  # HTML-escaped apostrophe
    ({"email": "nope"}, "Enter a valid email address"),
    ({"password": "short"}, "Use at least 8 characters."),
])
def test_create_rejects_invalid_details(client, database_factory, overrides, hint):
    admin_login(client)
    response = create_form(client, **overrides)
    html = response.get_data(as_text=True)
    assert response.status_code == 422 and hint in html
    assert PASSWORD not in html
    with database_factory() as database:
        assert database.scalar(select(func.count(Customer.id))) == 0


def test_create_rejects_an_email_already_in_use(client, database_factory):
    """UC-15 7a"""
    create_customer(database_factory)
    admin_login(client)
    response = create_form(client, email="CARA@example.edu")
    assert response.status_code == 409
    assert "Another account already uses this email." in response.get_data(as_text=True)


# ---------------------------------------------------------------- edit (FR-ADM-05, UC-15 steps 4-8)

def edit_form(client, customer_id, **overrides):
    csrf = csrf_from(client.get(f"/admin/customers/{customer_id}"))
    data = {"csrf_token": csrf, "name": "Cara Customer", "email": "cara@example.edu",
            "shipping_address": "12 Campus Drive, Dearborn", "new_password": "", **overrides}
    return client.post(f"/admin/customers/{customer_id}", data=data)


def test_account_page_shows_current_details(client, database_factory):
    """UC-15 step 5"""
    cara = create_customer(database_factory)
    admin_login(client)
    html = client.get(f"/admin/customers/{cara}").get_data(as_text=True)
    assert 'value="Cara Customer"' in html and 'value="cara@example.edu"' in html
    assert "12 Campus Drive, Dearborn" in html and "Disable account" in html


def test_admin_updates_customer_details(client, database_factory):
    """UC-15 steps 6-8; a blank new password keeps the old one."""
    cara = create_customer(database_factory)
    admin_login(client)
    response = edit_form(client, cara, name="Cara Updated", email="cara.new@example.edu")
    assert "Saved changes to Cara Updated." in client.get(response.headers["location"]).get_data(as_text=True)
    customer = get_customer(database_factory, cara)
    assert (customer.name, customer.email) == ("Cara Updated", "cara.new@example.edu")
    assert customer.check_password(PASSWORD)


def test_admin_can_set_a_new_password(client, database_factory):
    cara = create_customer(database_factory)
    admin_login(client)
    edit_form(client, cara, new_password="brand-new-pass")
    customer = get_customer(database_factory, cara)
    assert customer.check_password("brand-new-pass") and not customer.check_password(PASSWORD)


def test_edit_rejects_another_accounts_email(client, database_factory):
    """UC-15 7a"""
    create_customer(database_factory, "dev@example.edu", "Dev")
    cara = create_customer(database_factory)
    admin_login(client)
    response = edit_form(client, cara, email="dev@example.edu")
    assert response.status_code == 409
    assert get_customer(database_factory, cara).email == "cara@example.edu"


def test_edit_rejects_a_short_new_password(client, database_factory):
    cara = create_customer(database_factory)
    admin_login(client)
    response = edit_form(client, cara, new_password="short")
    assert response.status_code == 422
    assert get_customer(database_factory, cara).check_password(PASSWORD)


def test_unknown_customer_is_404(client):
    admin_login(client)
    assert client.get("/admin/customers/999").status_code == 404


# ---------------------------------------------------------------- enable / disable (FR-ADM-06, UC-15 4b, STM-02)

def test_disable_asks_for_confirmation_first(client, database_factory):
    cara = create_customer(database_factory)
    admin_login(client)
    html = client.get(f"/admin/customers/{cara}/disable").get_data(as_text=True)
    assert "Disable Cara Customer?" in html
    assert get_customer(database_factory, cara).is_active


def test_disabled_customer_cannot_log_in_until_enabled(client, database_factory):
    """UC-15 4b1 -> UC-06 5b, and STM-02 DISABLED -> ACTIVE."""
    cara = create_customer(database_factory)
    admin_login(client)
    html = confirm(client, f"/admin/customers/{cara}/disable").get_data(as_text=True)
    assert "Disabled Cara Customer. They can no longer log in." in html
    assert not get_customer(database_factory, cara).is_active

    client.post("/admin/logout", data={"csrf_token": csrf_from(client.get("/"))})
    assert customer_login(client).status_code == 403

    admin_login(client)
    html = confirm(client, f"/admin/customers/{cara}/enable").get_data(as_text=True)
    assert "Enabled Cara Customer. They can log in again." in html
    client.post("/admin/logout", data={"csrf_token": csrf_from(client.get("/"))})
    assert customer_login(client).status_code == 303


def test_disabling_logs_out_a_customer_who_is_logged_in(client, database_factory, app_client_factory):
    """STM-02: the customer's own browser loses access on its next request."""
    cara = create_customer(database_factory)
    customer_browser = app_client_factory()
    customer_login(customer_browser)
    assert customer_browser.get("/profile").status_code == 200

    admin_login(client)
    confirm(client, f"/admin/customers/{cara}/disable")
    assert customer_browser.get("/profile").status_code == 303


def test_disabling_twice_is_harmless(client, database_factory):
    cara = create_customer(database_factory, active=False)
    admin_login(client)
    assert "already disabled" in confirm(client, f"/admin/customers/{cara}/disable").get_data(as_text=True)


# ---------------------------------------------------------------- delete (FR-ADM-06, UC-15 4c, PB-054)

def give_customer_data(database_factory, customer_id):
    """A saved cart, a wishlist and one past order."""
    with database_factory() as database:
        customer = database.get(Customer, customer_id)
        PersistentCart(database, customer).add_item(database.get(Product, 1), 2)
        wishlist = Wishlist(customer_id=customer_id)
        wishlist.add_product(database.get(Product, 1))
        database.add(wishlist)
        order = Order(customer_id=customer_id, customer_name="Cara", email="cara@example.edu",
                      shipping_address="12 Campus Drive", total="10.00", submission_token="tok")
        order.items.append(OrderItem(product_id=1, product_name="Test Product", quantity=1, unit_price="10.00"))
        database.add(order)
        database.commit()


def test_delete_asks_for_confirmation_and_explains_what_is_kept(client, database_factory):
    """UC-15 4c1"""
    cara = create_customer(database_factory)
    give_customer_data(database_factory, cara)
    admin_login(client)
    html = client.get(f"/admin/customers/{cara}/delete").get_data(as_text=True)
    assert "Delete the account for Cara Customer?" in html
    assert "Their 1 past order will be kept" in html
    assert get_customer(database_factory, cara) is not None


def test_delete_removes_account_cart_and_wishlist_but_keeps_orders(client, database_factory):
    """PB-054 / ER-01: cart and wishlist cascade, orders are kept with customer_id NULL."""
    cara = create_customer(database_factory)
    give_customer_data(database_factory, cara)
    admin_login(client)
    html = confirm(client, f"/admin/customers/{cara}/delete").get_data(as_text=True)
    assert "Deleted the account for Cara Customer. 1 past order was kept." in html
    assert "No customer accounts yet." in html  # back on the list, which is now empty

    with database_factory() as database:
        assert database.get(Customer, cara) is None
        for model in (Cart, CartItem, Wishlist, WishlistItem):
            assert database.scalar(select(func.count(model.id))) == 0, model.__name__
        order = database.scalar(select(Order))
        assert order.customer_id is None and order.customer_name == "Cara" and len(order.items) == 1


def test_deleted_customer_cannot_log_in_and_their_email_is_free_again(client, database_factory):
    """STM-02 DELETED is final; the email can be registered again as a new account."""
    cara = create_customer(database_factory)
    admin_login(client)
    confirm(client, f"/admin/customers/{cara}/delete")
    client.post("/admin/logout", data={"csrf_token": csrf_from(client.get("/"))})
    assert customer_login(client).status_code == 401
    csrf = csrf_from(client.get("/register"))
    response = client.post("/register", data={"csrf_token": csrf, "name": "Cara Again", "email": "cara@example.edu",
                                              "password": PASSWORD, "confirm_password": PASSWORD})
    assert response.headers["location"] == "/login"


def test_customer_actions_require_csrf(client, database_factory):
    """NFR-SEC-03, SD-07 "Validate CSRF token"."""
    cara = create_customer(database_factory)
    admin_login(client)
    for action in ("disable", "delete"):
        assert client.post(f"/admin/customers/{cara}/{action}").status_code == 400
    customer = get_customer(database_factory, cara)
    assert customer is not None and customer.is_active
