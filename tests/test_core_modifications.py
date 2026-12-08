"""Regression tests for the Assignment 4 Task 2 core modifications.

Catalog search/filter/sort, cart rules, the persistent cart, guest-cart merge,
and transactional checkout. Each test names the requirement it verifies.
"""

import pytest
from sqlalchemy import func, select

import mini_shop.models as models_module
from mini_shop.cart import CartError, PersistentCart, merge_guest_cart, parse_quantity
from mini_shop.catalog import DEFAULT_SORT, CatalogCriteria
from mini_shop.models import Category, Customer, Order, OrderItem, Product
from conftest import csrf_from, field_from


# ---------------------------------------------------------------- helpers

def add_products(database_factory):
    """A second category and a few products with known names, prices and stock."""
    with database_factory() as database:
        test = database.scalar(select(Category).where(Category.name == "Test"))
        books = Category(name="Books")
        database.add(books)
        database.flush()
        database.add_all(
            [
                Product(name="Python Guide", description="Learn python fast", price="30.00", stock_quantity=3, category=books),
                Product(name="Algebra Book", description="Linear equations", price="5.00", stock_quantity=2, category=books),
                Product(name="Python Mug", description="Coffee mug", price="12.00", stock_quantity=4, category=test),
                Product(name="Hidden Python", description="Not shown", price="1.00", stock_quantity=9, category=books, is_active=False),
                Product(name="Sold Out", description="None left", price="8.00", stock_quantity=0, category=test),
            ]
        )
        database.commit()
        return books.id


def product_id(database_factory, name):
    with database_factory() as database:
        return database.scalar(select(Product.id).where(Product.name == name))


def add_to_cart(client, pid, quantity=1):
    csrf = csrf_from(client.get("/"))
    return client.post(f"/cart/items/{pid}", data={"csrf_token": csrf, "quantity": str(quantity)}, follow_redirects=True)


def set_quantity(client, pid, quantity):
    csrf = csrf_from(client.get("/cart"))
    return client.post(f"/cart/items/{pid}/quantity", data={"csrf_token": csrf, "quantity": str(quantity)}, follow_redirects=True)


def cart_quantities(client):
    with client.session_transaction() as flask_session:
        return dict(flask_session.get("cart", {}))


CHECKOUT_DATA = {"name": "Student Tester", "email": "student@example.edu", "address": "100 College Avenue"}


def submit_checkout(client, **overrides):
    page = client.get("/checkout")
    data = {
        "csrf_token": csrf_from(page),
        "submission_token": field_from(page, "submission_token"),
        **CHECKOUT_DATA,
        **overrides,
    }
    return client.post("/checkout", data=data), data


def order_count(database_factory):
    with database_factory() as database:
        return database.scalar(select(func.count(Order.id)))


def catalog_names(client, query=""):
    html = client.get(f"/?{query}").get_data(as_text=True)
    names = ["Test Product", "Python Guide", "Algebra Book", "Python Mug", "Hidden Python", "Sold Out"]
    shown = [name for name in names if f">{name}</a>" in html]
    return sorted(shown, key=html.index)


# ---------------------------------------------------------------- catalog (UC-02)

def test_keyword_search_matches_name_and_description_case_insensitive(client, database_factory):
    """FR-CAT-02"""
    add_products(database_factory)
    assert set(catalog_names(client, "q=PYTHON")) == {"Python Guide", "Python Mug"}
    assert catalog_names(client, "q=equations") == ["Algebra Book"]


def test_inactive_products_never_appear_in_search(client, database_factory):
    """FR-CAT-01: hidden products stay hidden even when they match."""
    add_products(database_factory)
    assert "Hidden Python" not in catalog_names(client, "q=hidden")


def test_category_filter(client, database_factory):
    """FR-CAT-03"""
    books_id = add_products(database_factory)
    assert set(catalog_names(client, f"category={books_id}")) == {"Python Guide", "Algebra Book"}


def test_sort_by_price_both_directions(client, database_factory):
    """FR-CAT-04"""
    books_id = add_products(database_factory)
    assert catalog_names(client, f"category={books_id}&sort=price_asc") == ["Algebra Book", "Python Guide"]
    assert catalog_names(client, f"category={books_id}&sort=price_desc") == ["Python Guide", "Algebra Book"]


def test_search_filter_and_sort_combine(client, database_factory):
    """FR-CAT-05: keyword AND category AND sort are applied together."""
    books_id = add_products(database_factory)
    assert catalog_names(client, f"q=python&category={books_id}&sort=price_asc") == ["Python Guide"]


def test_no_match_shows_message_with_clear_link(client, database_factory):
    """UC-02 5a"""
    add_products(database_factory)
    html = client.get("/?q=zzzz").get_data(as_text=True)
    assert "No products match your search." in html
    assert "Clear search and filters" in html


def test_catalog_criteria_ignores_bad_input():
    """Unit: invalid sort and category values fall back to defaults instead of erroring."""
    criteria = CatalogCriteria.from_args({"q": "  two   words ", "category": "abc", "sort": "drop table"})
    assert criteria.keyword == "two words"
    assert criteria.category_id is None
    assert criteria.sort == DEFAULT_SORT


# ---------------------------------------------------------------- cart rules (UC-03)

@pytest.mark.parametrize("raw", ["", "abc", "1.5", "1e3", None])
def test_parse_quantity_rejects_non_integers(raw):
    """Unit, FR-CRT-04"""
    with pytest.raises(CartError):
        parse_quantity(raw)


def test_parse_quantity_keeps_sign_so_negative_can_be_rejected():
    assert parse_quantity(" -2 ") == -2
    assert parse_quantity("+3") == 3


def test_add_more_than_stock_is_rejected(client):
    """FR-CRT-04: the test product has 5 in stock."""
    response = add_to_cart(client, 1, 6)
    assert "Only 5 of Test Product available" in response.get_data(as_text=True)
    assert cart_quantities(client) == {}


def test_repeated_add_cannot_exceed_stock(client):
    """UC-03 1a: adding again increases the line, still capped by stock."""
    add_to_cart(client, 1, 3)
    response = add_to_cart(client, 1, 3)
    assert "3 already in your cart" in response.get_data(as_text=True)
    assert cart_quantities(client) == {"1": 3}


def test_out_of_stock_product_cannot_be_added(client, database_factory):
    """UC-03 2a"""
    add_products(database_factory)
    response = add_to_cart(client, product_id(database_factory, "Sold Out"))
    assert "Sold Out is out of stock." in response.get_data(as_text=True)
    assert cart_quantities(client) == {}


def test_negative_quantity_is_rejected_and_previous_kept(client):
    """FR-CRT-04, UC-03 8a"""
    add_to_cart(client, 1, 2)
    response = set_quantity(client, 1, -1)
    assert "Quantity cannot be negative." in response.get_data(as_text=True)
    assert cart_quantities(client) == {"1": 2}


def test_zero_quantity_removes_item(client):
    """FR-CRT-04, UC-03 8b"""
    add_to_cart(client, 1, 2)
    set_quantity(client, 1, 0)
    assert cart_quantities(client) == {}


def test_quantity_above_stock_is_rejected(client):
    """FR-CRT-04, UC-03 8c"""
    add_to_cart(client, 1, 2)
    response = set_quantity(client, 1, 9)
    assert "Only 5 of Test Product available" in response.get_data(as_text=True)
    assert cart_quantities(client) == {"1": 2}


def test_update_quantity_and_total(client):
    """FR-CRT-03"""
    add_to_cart(client, 1, 1)
    html = set_quantity(client, 1, 3).get_data(as_text=True)
    assert "Total: <strong>$30.00</strong>" in html


def test_remove_item(client):
    """FR-CRT-02"""
    add_to_cart(client, 1, 2)
    csrf = csrf_from(client.get("/cart"))
    response = client.post("/cart/items/1/remove", data={"csrf_token": csrf}, follow_redirects=True)
    assert "Your cart is empty." in response.get_data(as_text=True)


def test_cart_change_without_csrf_token_is_rejected(client):
    """NFR-SEC-03"""
    response = client.post("/cart/items/1", data={"quantity": "1"})
    assert response.status_code == 400
    assert "could not accept that request" in response.get_data(as_text=True)
    assert cart_quantities(client) == {}


# ---------------------------------------------------------------- persistent cart and merge (FR-CRT-05, FR-CRT-06)

def make_customer(database):
    customer = Customer(name="Cara Customer", email="cara@example.edu")
    customer.set_password("a-long-password")
    database.add(customer)
    database.flush()
    return customer


def test_persistent_cart_survives_a_new_database_session(database_factory):
    """FR-CRT-05: the saved cart is stored in the database, not the session."""
    with database_factory() as database:
        customer = make_customer(database)
        PersistentCart(database, customer).add_item(database.get(Product, 1), 2)
        database.commit()
        customer_id = customer.id
    with database_factory() as database:
        cart = PersistentCart(database, database.get(Customer, customer_id))
        assert [(line.product.name, line.quantity) for line in cart.lines()] == [("Test Product", 2)]


def test_persistent_cart_applies_the_same_quantity_rules(database_factory):
    """FR-CRT-04 for registered customers."""
    with database_factory() as database:
        cart = PersistentCart(database, make_customer(database))
        product = database.get(Product, 1)
        cart.add_item(product, 2)
        with pytest.raises(CartError):
            cart.set_quantity(product, 6)
        assert cart.set_quantity(product, 0) == 0
        assert cart.lines() == []


def test_merge_adds_caps_and_skips(database_factory):
    """FR-CRT-06, UC-07 2a and 3a."""
    add_products(database_factory)
    with database_factory() as database:
        customer = make_customer(database)
        cart = PersistentCart(database, customer)
        cart.add_item(database.get(Product, 1), 4)  # 4 of 5 already saved
        mug = database.scalar(select(Product).where(Product.name == "Python Mug"))
        sold_out = database.scalar(select(Product).where(Product.name == "Sold Out"))
        guest_items = {"1": 3, str(mug.id): 2, str(sold_out.id): 1, "9999": 1}

        result = merge_guest_cart(database, guest_items, customer)

        assert result.capped == ["Test Product"]
        assert result.added == ["Python Mug"]
        assert sorted(result.skipped) == ["A removed product", "Sold Out"]
        quantities = {line.product.name: line.quantity for line in cart.lines()}
        assert quantities == {"Test Product": 5, "Python Mug": 2}


# ---------------------------------------------------------------- checkout (UC-04)

def test_checkout_creates_order_reduces_stock_and_clears_cart(client, database_factory):
    """FR-ORD-03, FR-ORD-04, FR-ORD-05"""
    add_to_cart(client, 1, 2)
    response, _ = submit_checkout(client)
    assert response.status_code == 303
    html = client.get(response.headers["location"]).get_data(as_text=True)
    assert "Order received" in html and "100 College Avenue" in html
    assert cart_quantities(client) == {}
    with database_factory() as database:
        order = database.scalar(select(Order))
        assert order.status == "Pending"
        assert order.shipping_address == "100 College Avenue"
        assert [(i.product_name, i.quantity, str(i.unit_price)) for i in order.items] == [("Test Product", 2, "10.00")]
        assert database.get(Product, 1).stock_quantity == 3


def test_invalid_checkout_fields_are_rejected_and_kept(client, database_factory):
    """FR-ORD-02 server side, UC-04 4a"""
    add_to_cart(client, 1)
    response, _ = submit_checkout(client, email="not-an-email", address="short")
    html = response.get_data(as_text=True)
    assert response.status_code == 422
    assert "Enter a valid email address" in html
    assert "Enter a full shipping address" in html
    assert 'value="Student Tester"' in html
    assert order_count(database_factory) == 0


def test_resubmitting_the_same_checkout_creates_one_order(client, database_factory):
    """FR-ORD-06, UC-04 5a"""
    add_to_cart(client, 1)
    first, data = submit_checkout(client)
    second = client.post("/checkout", data=data)
    assert second.status_code == 303
    assert second.headers["location"] == first.headers["location"]
    assert order_count(database_factory) == 1


def test_stock_change_before_checkout_keeps_cart_and_creates_nothing(client, database_factory):
    """FR-CRT-07, UC-04 6a: another shopper bought the stock first."""
    add_to_cart(client, 1, 3)
    page = client.get("/checkout")
    with database_factory() as database:
        database.get(Product, 1).stock_quantity = 1
        database.commit()
    data = {"csrf_token": csrf_from(page), "submission_token": field_from(page, "submission_token"), **CHECKOUT_DATA}
    response = client.post("/checkout", data=data, follow_redirects=True)
    assert "Only 1 of Test Product left" in response.get_data(as_text=True)
    assert cart_quantities(client) == {"1": 3}
    assert order_count(database_factory) == 0


def test_failure_mid_checkout_leaves_no_partial_order(client, database_factory, monkeypatch):
    """NFR-REL-01, UC-04 7a: an error after the order rows are written rolls everything back."""
    add_to_cart(client, 1, 2)

    def broken_reduce_stock(self, quantity):
        raise ValueError("simulated database failure")

    monkeypatch.setattr(models_module.Product, "reduce_stock", broken_reduce_stock)
    response, _ = submit_checkout(client)
    assert "We could not save your order" in response.get_data(as_text=True)
    with database_factory() as database:
        assert database.scalar(select(func.count(Order.id))) == 0
        assert database.scalar(select(func.count(OrderItem.id))) == 0
        assert database.get(Product, 1).stock_quantity == 5
    assert cart_quantities(client) == {"1": 2}


def test_checkout_without_csrf_token_creates_no_order(client, database_factory):
    """NFR-SEC-03, UC-04 4b"""
    add_to_cart(client, 1)
    page = client.get("/checkout")
    response = client.post("/checkout", data={"submission_token": field_from(page, "submission_token"), **CHECKOUT_DATA})
    assert response.status_code == 400
    assert order_count(database_factory) == 0


def test_empty_cart_cannot_reach_checkout(client):
    """UC-04 2a"""
    response = client.get("/checkout", follow_redirects=True)
    assert "Your cart is empty." in response.get_data(as_text=True)


def test_order_confirmation_is_private_to_the_session_that_placed_it(client, database_factory):
    """FR-ORD-05: another visitor cannot open someone else's confirmation by URL."""
    add_to_cart(client, 1)
    response, _ = submit_checkout(client)
    location = response.headers["location"]
    with client.session_transaction() as flask_session:
        flask_session.clear()
    assert client.get(location).status_code == 404


# ---------------------------------------------------------------- admin stock (FR-ADM-09)

def admin_login(client):
    csrf = csrf_from(client.get("/admin/login"))
    client.post("/admin/login", data={"csrf_token": csrf, "username": "admin", "password": "test-password"})


def test_admin_sets_stock_quantity(client, database_factory):
    """FR-ADM-09"""
    admin_login(client)
    csrf = csrf_from(client.get("/admin/products/1/edit"))
    client.post(
        "/admin/products/1/edit",
        data={"csrf_token": csrf, "name": "Test Product", "description": "Example", "price": "10.00",
              "category_id": "1", "stock_quantity": "42", "is_active": "on"},
    )
    with database_factory() as database:
        assert database.get(Product, 1).stock_quantity == 42


def test_admin_rejects_negative_stock(client, database_factory):
    """FR-ADM-09"""
    admin_login(client)
    csrf = csrf_from(client.get("/admin/products/1/edit"))
    response = client.post(
        "/admin/products/1/edit",
        data={"csrf_token": csrf, "name": "Test Product", "price": "10.00", "category_id": "1", "stock_quantity": "-3"},
    )
    assert response.status_code == 422
    with database_factory() as database:
        assert database.get(Product, 1).stock_quantity == 5
