"""System integration checks (Assignment 4, Task 4).

Each test exercises several features together through the app, the way a user
would, or checks that two layers of the design agree with each other. The
Integration Checklist names the test that verifies each interaction.
"""

import re
from urllib.parse import urlparse

import pytest
from sqlalchemy import Integer, String, inspect as sa_inspect, select
from werkzeug.exceptions import MethodNotAllowed, NotFound

import mini_shop.main as main_module
from mini_shop.database import Base
from mini_shop.models import Cart, CartItem, Customer, Order, Product
from mini_shop import schemas
from conftest import csrf_from, field_from


PASSWORD = "correct-horse-1"
CHECKOUT = {"name": "Cara Customer", "email": "cara@example.edu", "address": "100 College Avenue, Dearborn"}


# ---------------------------------------------------------------- helpers

def register_and_login(client, email="cara@example.edu"):
    csrf = csrf_from(client.get("/register"))
    client.post("/register", data={"csrf_token": csrf, "name": "Cara Customer", "email": email,
                                   "password": PASSWORD, "confirm_password": PASSWORD})
    csrf = csrf_from(client.get("/login"))
    return client.post("/login", data={"csrf_token": csrf, "email": email, "password": PASSWORD})


def add_to_cart(client, product_id, quantity=1):
    csrf = csrf_from(client.get("/"))
    return client.post(f"/cart/items/{product_id}", data={"csrf_token": csrf, "quantity": str(quantity)},
                       follow_redirects=True)


def checkout(client, **overrides):
    page = client.get("/checkout")
    if page.status_code != 200:
        return page
    data = {"csrf_token": csrf_from(page), "submission_token": field_from(page, "submission_token"),
            **CHECKOUT, **overrides}
    return client.post("/checkout", data=data)


def admin_login(client):
    csrf = csrf_from(client.get("/admin/login"))
    client.post("/admin/login", data={"csrf_token": csrf, "username": "admin", "password": "test-password"})


def admin_set_status(client, order_id, status):
    csrf = csrf_from(client.get(f"/admin/orders/{order_id}"))
    return client.post(f"/admin/orders/{order_id}/status", data={"csrf_token": csrf, "status": status},
                       follow_redirects=True)


def stock_of(database_factory, product_id=1):
    with database_factory() as database:
        return database.get(Product, product_id).stock_quantity


# ---------------------------------------------------------------- full customer journey

def test_guest_to_registered_customer_journey(client, database_factory, app_client_factory):
    """Search -> guest cart -> register -> login merge -> checkout -> history -> admin status -> customer sees it."""
    shopper = app_client_factory()
    assert "Test Product" in shopper.get("/?q=test&sort=price_asc").get_data(as_text=True)
    add_to_cart(shopper, 1, 2)

    register_and_login(shopper)
    cart_page = shopper.get("/cart").get_data(as_text=True)
    assert "Your cart is saved to your account." in cart_page and "Total: <strong>$20.00</strong>" in cart_page

    response = checkout(shopper)
    assert response.status_code == 303
    with database_factory() as database:
        order = database.scalar(select(Order))
        assert order.customer.email == "cara@example.edu" and order.items[0].quantity == 2
    assert f"Order #{order.id}<" in shopper.get("/orders").get_data(as_text=True)

    admin_login(client)
    admin_set_status(client, order.id, "Processing")
    detail = shopper.get(f"/orders/{order.id}").get_data(as_text=True)
    assert "Processing" in detail and "100 College Avenue, Dearborn" in detail


# ---------------------------------------------------------------- stock across checkout, catalog, wishlist, cancellation

def test_stock_flows_through_checkout_catalog_and_cancellation(client, database_factory, app_client_factory):
    shopper = app_client_factory()
    register_and_login(shopper)
    add_to_cart(shopper, 1, 5)                     # all 5 in stock
    checkout(shopper)
    assert stock_of(database_factory) == 0

    catalog = shopper.get("/").get_data(as_text=True)
    assert ">Out of stock<" in catalog
    assert "Test Product is out of stock." in add_to_cart(shopper, 1).get_data(as_text=True)
    csrf = csrf_from(shopper.get("/"))
    shopper.post("/wishlist/add", data={"csrf_token": csrf, "product_id": "1"})
    assert "Your wishlist is empty." in shopper.get("/wishlist").get_data(as_text=True)

    with database_factory() as database:
        order_id = database.scalar(select(Order.id))
    admin_login(client)
    admin_set_status(client, order_id, "Cancelled")
    assert stock_of(database_factory) == 5
    assert "Added Test Product to your cart." in add_to_cart(shopper, 1).get_data(as_text=True)


# ---------------------------------------------------------------- saved cart and checkout

def test_registered_checkout_failure_keeps_saved_cart_and_success_clears_it(client, database_factory):
    """FR-CRT-07 for registered customers: the cart lives in the database."""
    register_and_login(client)
    add_to_cart(client, 1, 2)
    with database_factory() as database:
        customer_id = database.scalar(select(Customer.id))

    def saved_lines():
        with database_factory() as database:
            cart = database.scalar(select(Cart).where(Cart.customer_id == customer_id))
            return [(item.product_id, item.quantity) for item in cart.items] if cart else []

    with database_factory() as database:           # someone else buys most of the stock
        database.get(Product, 1).stock_quantity = 1
        database.commit()
    checkout(client)
    assert saved_lines() == [(1, 2)]

    with database_factory() as database:
        database.get(Product, 1).stock_quantity = 5
        database.commit()
    assert checkout(client).status_code == 303
    assert saved_lines() == []
    assert "Cart (0)" in client.get("/").get_data(as_text=True)


# ---------------------------------------------------------------- admin product changes reach carts and wishlists

def test_hidden_product_blocks_checkout_and_is_marked_on_wishlist(client, database_factory, app_client_factory):
    shopper = app_client_factory()
    register_and_login(shopper)
    add_to_cart(shopper, 1, 1)
    csrf = csrf_from(shopper.get("/"))
    shopper.post("/wishlist/add", data={"csrf_token": csrf, "product_id": "1"})

    admin_login(client)
    csrf = csrf_from(client.get("/admin/products/1/edit"))
    client.post("/admin/products/1/edit", data={"csrf_token": csrf, "name": "Test Product", "description": "Example",
                                                "price": "10.00", "category_id": "1", "stock_quantity": "5"})  # unchecked = hidden

    assert "No longer available. Remove it to continue." in shopper.get("/cart").get_data(as_text=True)
    blocked = shopper.get("/checkout", follow_redirects=True).get_data(as_text=True)
    assert "need attention before you can check out" in blocked
    assert 'data-testid="unavailable"' in shopper.get("/wishlist").get_data(as_text=True)
    assert shopper.get("/products/1").status_code == 404


# ---------------------------------------------------------------- customer and admin sessions

def test_customer_and_admin_sessions_do_not_mix(client, database_factory):
    """Logging in as one role ends the other role's session in the same browser."""
    register_and_login(client)
    admin_login(client)
    with client.session_transaction() as flask_session:
        assert "admin_id" in flask_session and "customer_id" not in flask_session
    assert client.get("/profile").status_code == 303

    csrf = csrf_from(client.get("/login"))
    client.post("/login", data={"csrf_token": csrf, "email": "cara@example.edu", "password": PASSWORD})
    with client.session_transaction() as flask_session:
        assert "customer_id" in flask_session and "admin_id" not in flask_session
    assert client.get("/admin").headers["location"] == "/admin/login"


def test_customer_cannot_reach_admin_pages(client, database_factory):
    register_and_login(client)
    for url in ("/admin", "/admin/customers", "/admin/orders"):
        response = client.get(url)
        assert response.status_code == 303 and response.headers["location"] == "/admin/login"


# ---------------------------------------------------------------- layer consistency (SQLAlchemy models <-> ER-01)

ER01_TABLES = {"customer", "admin", "category", "product", "cart", "cart_item",
               "wishlist", "wishlist_item", "orders", "order_item"}

# ER-01 / data dictionary foreign keys and their ON DELETE rules.
ER01_FOREIGN_KEYS = {
    ("product", "category_id"): ("category", "SET NULL"),
    ("cart", "customer_id"): ("customer", "CASCADE"),
    ("cart_item", "cart_id"): ("cart", "CASCADE"),
    ("cart_item", "product_id"): ("product", "CASCADE"),
    ("wishlist", "customer_id"): ("customer", "CASCADE"),
    ("wishlist_item", "wishlist_id"): ("wishlist", "CASCADE"),
    ("wishlist_item", "product_id"): ("product", "CASCADE"),
    ("orders", "customer_id"): ("customer", "SET NULL"),
    ("order_item", "order_id"): ("orders", "CASCADE"),
    ("order_item", "product_id"): ("product", "SET NULL"),
}


def test_models_match_er01_tables_and_foreign_keys():
    assert set(Base.metadata.tables) == ER01_TABLES
    actual = {}
    for table in Base.metadata.tables.values():
        for fk in table.foreign_keys:
            actual[(table.name, fk.parent.name)] = (fk.column.table.name, fk.ondelete)
    assert actual == ER01_FOREIGN_KEYS


def test_database_enforces_the_foreign_key_rules(database_factory):
    """The rules are live in the database, not only declared (SQLite foreign keys are switched on)."""
    with database_factory() as database:
        foreign_keys = database.connection().exec_driver_sql("PRAGMA foreign_keys").scalar()
        assert foreign_keys == 1
        inspector = sa_inspect(database.connection())
        rules = {(t, fk["constrained_columns"][0]): (fk["referred_table"], fk["options"].get("ondelete"))
                 for t in inspector.get_table_names() for fk in inspector.get_foreign_keys(t)}
    assert rules == ER01_FOREIGN_KEYS


# ---------------------------------------------------------------- layer consistency (validation models <-> columns)

# (form model, field) -> (table, column): a value the form accepts must fit the column.
FORM_TO_COLUMN = {
    (schemas.CheckoutForm, "name"): ("orders", "customer_name"),
    (schemas.CheckoutForm, "email"): ("orders", "email"),
    (schemas.RegistrationForm, "name"): ("customer", "name"),
    (schemas.RegistrationForm, "email"): ("customer", "email"),
    (schemas.ProfileForm, "name"): ("customer", "name"),
    (schemas.ProfileForm, "email"): ("customer", "email"),
    (schemas.AdminCustomerCreateForm, "name"): ("customer", "name"),
    (schemas.ProductForm, "name"): ("product", "name"),
    (schemas.ProductForm, "image_url"): ("product", "image_url"),
}


def form_max_length(model, field):
    for rule in model.model_fields[field].metadata:
        if getattr(rule, "max_length", None) is not None:
            return rule.max_length
    return None


@pytest.mark.parametrize("form_field, column", list(FORM_TO_COLUMN.items()),
                         ids=[f"{m.__name__}.{f}" for m, f in FORM_TO_COLUMN])
def test_validation_limits_fit_the_database_columns(form_field, column):
    model, field = form_field
    table, column_name = column
    column_type = Base.metadata.tables[table].c[column_name].type
    assert isinstance(column_type, String)
    assert form_max_length(model, field) == column_type.length


# ---------------------------------------------------------------- routes <-> templates (link checker)

def populate(database_factory):
    """One of everything so every kind of page has something to show."""
    with database_factory() as database:
        customer = Customer.create_account("Cara Customer", "cara@example.edu", PASSWORD, "12 Campus Drive")
        database.add(customer)
        database.flush()
        order = Order(customer_id=customer.id, customer_name="Cara", email="cara@example.edu",
                      shipping_address="12 Campus Drive", total="10.00", submission_token="tok")
        database.add(order)
        database.commit()


def crawl(client, start_pages):
    """Visit every same-site link reachable from the start pages; check every form target exists."""
    adapter = main_module.app.url_map.bind("localhost")
    seen, queue, problems = set(), list(start_pages), []
    while queue:
        path = queue.pop()
        if path in seen:
            continue
        seen.add(path)
        response = client.get(path)
        if response.status_code >= 500:
            problems.append(f"{path} -> {response.status_code}")
            continue
        if response.status_code != 200 or not response.mimetype == "text/html":
            continue
        html = response.get_data(as_text=True)
        for href in re.findall(r'href="([^"#]+)"', html):
            parsed = urlparse(href)
            if parsed.netloc or parsed.scheme:
                continue
            try:
                adapter.match(parsed.path, method="GET")
            except (NotFound, MethodNotAllowed):
                problems.append(f"broken link on {path}: {href}")
                continue
            if not parsed.path.startswith("/static/"):
                queue.append(href)
        for method, action in re.findall(r'<form[^>]*method="(\w+)"[^>]*action="([^"]+)"', html):
            try:
                adapter.match(urlparse(action).path, method=method.upper())
            except (NotFound, MethodNotAllowed):
                problems.append(f"form on {path} posts to missing route: {method.upper()} {action}")
    return seen, problems


@pytest.mark.parametrize("role", ["guest", "customer", "admin"])
def test_every_reachable_page_renders_and_every_link_and_form_has_a_route(client, database_factory, role):
    populate(database_factory)
    add_to_cart(client, 1)
    start = ["/", "/cart", "/login", "/register"]
    if role == "customer":
        csrf = csrf_from(client.get("/login"))
        client.post("/login", data={"csrf_token": csrf, "email": "cara@example.edu", "password": PASSWORD})
        csrf = csrf_from(client.get("/"))
        client.post("/wishlist/add", data={"csrf_token": csrf, "product_id": "1"})
        start += ["/profile", "/profile/edit", "/orders", "/wishlist", "/checkout"]
    if role == "admin":
        admin_login(client)
        start += ["/admin", "/admin/customers", "/admin/orders"]
    seen, problems = crawl(client, start)
    assert problems == []
    assert len(seen) >= len(start)
