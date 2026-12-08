"""Inherited starter tests (kept as regression tests for the baseline behavior)."""

from sqlalchemy import select

from mini_shop.models import Order
from conftest import csrf_from


def test_catalog_lists_products(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "Test Product" in response.get_data(as_text=True)


def test_health_endpoint(client):
    assert client.get("/api/health").get_json() == {"status": "ok"}


def test_add_to_cart(client):
    csrf = csrf_from(client.get("/"))
    response = client.post(
        "/cart/items/1",
        data={"csrf_token": csrf},
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert "Cart (1)" in response.get_data(as_text=True)


def test_admin_page_requires_login(client):
    response = client.get("/admin", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/admin/login"


def test_admin_can_log_in(client):
    csrf = csrf_from(client.get("/admin/login"))
    response = client.post(
        "/admin/login",
        data={
            "csrf_token": csrf,
            "username": "admin",
            "password": "test-password",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert "Inventory" in response.get_data(as_text=True)


def test_checkout_creates_order(client, database_factory):
    csrf = csrf_from(client.get("/"))
    client.post("/cart/items/1", data={"csrf_token": csrf})
    csrf = csrf_from(client.get("/checkout"))
    response = client.post(
        "/checkout",
        data={
            "csrf_token": csrf,
            "name": "Student Tester",
            "email": "student@example.edu",
            "address": "100 College Avenue",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert "Order received" in response.get_data(as_text=True)
    with database_factory() as database:
        order = database.scalar(select(Order))
        assert order is not None
        assert order.items[0].product_name == "Test Product"
