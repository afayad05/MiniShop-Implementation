"""Administrator product and category management (UC-13, UC-14, FR-ADM-01 to FR-ADM-03)."""

import re

import pytest
from sqlalchemy import func, select

import mini_shop.main as main_module
from mini_shop.cart import PersistentCart
from mini_shop.models import CartItem, Category, Customer, Order, OrderItem, Product
from conftest import csrf_from


def admin_login(client):
    csrf = csrf_from(client.get("/admin/login"))
    client.post("/admin/login", data={"csrf_token": csrf, "username": "admin", "password": "test-password"})


def admin_routes():
    for rule in main_module.app.url_map.iter_rules():
        if rule.rule.startswith("/admin") and rule.endpoint not in ("admin.login_page", "admin.login", "admin.logout"):
            url = re.sub(r"<int:\w+>", "1", rule.rule)  # any id parameter, for routes added later too
            for method in sorted(rule.methods - {"HEAD", "OPTIONS"}):
                yield method, url


@pytest.mark.parametrize("method, url", list(admin_routes()))
def test_every_admin_route_requires_admin_login(client, database_factory, method, url):
    """UC-13: no admin page or action is reachable without an administrator session."""
    response = client.open(url, method=method)
    assert response.status_code == 303
    assert response.headers["location"] == "/admin/login"
    with database_factory() as database:
        assert database.get(Product, 1) is not None
        assert database.get(Category, 1) is not None


# ---------------------------------------------------------------- product delete with confirmation (UC-14 4a)

def test_product_delete_asks_for_confirmation_first(client, database_factory):
    """UC-14 4a1: opening Delete shows a confirmation page and deletes nothing."""
    admin_login(client)
    html = client.get("/admin/products/1/delete").get_data(as_text=True)
    assert "Delete “Test Product”?" in html
    assert 'action="/admin/products/1/delete"' in html
    with database_factory() as database:
        assert database.get(Product, 1) is not None


def test_confirmed_product_delete_updates_carts_and_keeps_order_history(client, database_factory):
    """UC-14 4a1 confirmed; ER-01 cascades: cart lines go, order lines keep their copied name."""
    with database_factory() as database:
        customer = Customer(name="Cara", email="cara@example.edu")
        customer.set_password("a-long-password")
        database.add(customer)
        database.flush()
        PersistentCart(database, customer).add_item(database.get(Product, 1), 1)
        order = Order(customer_name="Cara", email="cara@example.edu", shipping_address="1 Main Street",
                      total="10.00", submission_token="token-1")
        order.items.append(OrderItem(product_id=1, product_name="Test Product", quantity=1, unit_price="10.00"))
        database.add(order)
        database.commit()

    admin_login(client)
    csrf = csrf_from(client.get("/admin/products/1/delete"))
    response = client.post("/admin/products/1/delete", data={"csrf_token": csrf}, follow_redirects=True)
    assert "Deleted Test Product." in response.get_data(as_text=True)

    with database_factory() as database:
        assert database.get(Product, 1) is None
        assert database.scalar(select(func.count(CartItem.id))) == 0
        item = database.scalar(select(OrderItem))
        assert (item.product_id, item.product_name) == (None, "Test Product")


def test_product_delete_without_csrf_is_rejected(client, database_factory):
    """NFR-SEC-03"""
    admin_login(client)
    assert client.post("/admin/products/1/delete").status_code == 400
    with database_factory() as database:
        assert database.get(Product, 1) is not None


# ---------------------------------------------------------------- category delete (UC-14 4b, ER-01 SET NULL)

def test_category_delete_confirmation_explains_the_effect(client):
    admin_login(client)
    html = client.get("/admin/categories/1/delete").get_data(as_text=True)
    assert "Delete the category “Test”?" in html
    assert "1 product in this category will become Uncategorized." in html


def test_deleting_a_category_leaves_its_products_uncategorized(client, database_factory):
    """FR-ADM-03, ER-01 product.category_id ON DELETE SET NULL."""
    admin_login(client)
    csrf = csrf_from(client.get("/admin/categories/1/delete"))
    response = client.post("/admin/categories/1/delete", data={"csrf_token": csrf}, follow_redirects=True)
    assert "Deleted category Test. 1 product is now Uncategorized." in response.get_data(as_text=True)

    with database_factory() as database:
        assert database.get(Category, 1) is None
        assert database.get(Product, 1).category_id is None

    catalog = client.get("/").get_data(as_text=True)
    assert "Test Product" in catalog and "Uncategorized" in catalog
    assert "Uncategorized" in client.get("/products/1").get_data(as_text=True)


# ---------------------------------------------------------------- product form category choice

def product_data(csrf, **overrides):
    data = {"csrf_token": csrf, "name": "New Item", "description": "", "price": "3.50",
            "category_id": "", "stock_quantity": "4", "is_active": "on"}
    data.update(overrides)
    return data


def test_admin_can_create_an_uncategorized_product(client, database_factory):
    """FR-ADM-02 with ER-01 product.category_id NULL."""
    admin_login(client)
    csrf = csrf_from(client.get("/admin/products/new"))
    client.post("/admin/products/new", data=product_data(csrf))
    with database_factory() as database:
        product = database.scalar(select(Product).where(Product.name == "New Item"))
        assert product is not None and product.category_id is None and product.stock_quantity == 4


def test_admin_cannot_assign_a_category_that_does_not_exist(client, database_factory):
    admin_login(client)
    csrf = csrf_from(client.get("/admin/products/new"))
    response = client.post("/admin/products/new", data=product_data(csrf, category_id="999"))
    assert response.status_code == 422
    assert "Choose an existing category or Uncategorized." in response.get_data(as_text=True)
    with database_factory() as database:
        assert database.scalar(select(Product).where(Product.name == "New Item")) is None
