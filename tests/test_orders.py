"""Customer order history and order details (FR-ORD-07, FR-ORD-08, UC-10, UC-11)."""

from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from mini_shop.models import Customer, Order, OrderItem
from conftest import csrf_from, field_from


PASSWORD = "correct-horse-1"


def create_customer(database_factory, email):
    with database_factory() as database:
        customer = Customer.create_account(email.split("@")[0].title(), email, PASSWORD)
        database.add(customer)
        database.commit()
        return customer.id


def login(client, email):
    csrf = csrf_from(client.get("/login"))
    client.post("/login", data={"csrf_token": csrf, "email": email, "password": PASSWORD})


def add_order(database_factory, customer_id, placed, total="10.00", status="Pending", token=None):
    """An order placed at a known time; customer_id None is a guest order."""
    with database_factory() as database:
        order = Order(
            customer_id=customer_id, customer_name="Someone", email="someone@example.edu",
            shipping_address="1 Main Street, Dearborn", total=total, status=status,
            submission_token=token or f"token-{placed.isoformat()}-{customer_id}", created_at=placed,
        )
        order.items.append(OrderItem(product_id=1, product_name="Test Product", quantity=1, unit_price=total))
        database.add(order)
        database.commit()
        return order.id


def day(n):
    return datetime(2026, 11, n, 12, 0, tzinfo=UTC)


# ---------------------------------------------------------------- order history (UC-10)

def test_history_requires_login(client):
    """UC-10 precondition"""
    response = client.get("/orders")
    assert response.status_code == 303 and response.headers["location"] == "/login?next=/orders"


def test_history_with_no_orders_says_so(client, database_factory):
    """UC-10 2a"""
    create_customer(database_factory, "cara@example.edu")
    login(client, "cara@example.edu")
    html = client.get("/orders").get_data(as_text=True)
    assert "No orders yet." in html


def test_history_lists_only_my_orders_newest_first(client, database_factory):
    """FR-ORD-07, UC-10 steps 2-3"""
    me = create_customer(database_factory, "cara@example.edu")
    other = create_customer(database_factory, "dev@example.edu")
    oldest = add_order(database_factory, me, day(1))
    newest = add_order(database_factory, me, day(9))
    middle = add_order(database_factory, me, day(5))
    not_mine = add_order(database_factory, other, day(7))
    guest = add_order(database_factory, None, day(8))

    login(client, "cara@example.edu")
    html = client.get("/orders").get_data(as_text=True)
    positions = [html.index(f"Order #{order_id}<") for order_id in (newest, middle, oldest)]
    assert positions == sorted(positions)
    assert f"Order #{not_mine}<" not in html and f"Order #{guest}<" not in html
    assert f'href="/orders/{newest}"' in html


# ---------------------------------------------------------------- order details (UC-11)

def test_details_show_the_full_order(client, database_factory):
    """FR-ORD-08, UC-11 step 3: number, date, status, shipping, items, total."""
    me = create_customer(database_factory, "cara@example.edu")
    order_id = add_order(database_factory, me, day(3), total="24.50", status="Shipped")
    login(client, "cara@example.edu")
    html = client.get(f"/orders/{order_id}").get_data(as_text=True)
    for expected in (f"Order #{order_id}", "November 03, 2026", "Shipped", "1 Main Street, Dearborn",
                     "Test Product", "$24.50"):
        assert expected in html


@pytest.mark.parametrize("owner", ["other customer", "guest", "missing"])
def test_details_of_an_order_that_is_not_mine_are_not_shown(client, database_factory, owner):
    """UC-11 2a: an edited URL reveals nothing, and looks the same as a missing order."""
    create_customer(database_factory, "cara@example.edu")
    other = create_customer(database_factory, "dev@example.edu")
    order_id = {
        "other customer": lambda: add_order(database_factory, other, day(2)),
        "guest": lambda: add_order(database_factory, None, day(2)),
        "missing": lambda: 9999,
    }[owner]()
    login(client, "cara@example.edu")
    response = client.get(f"/orders/{order_id}")
    assert response.status_code == 404
    assert "1 Main Street" not in response.get_data(as_text=True)


def test_details_require_login(client, database_factory):
    me = create_customer(database_factory, "cara@example.edu")
    order_id = add_order(database_factory, me, day(2))
    response = client.get(f"/orders/{order_id}")
    assert response.status_code == 303 and response.headers["location"] == f"/login?next=/orders/{order_id}"


# ---------------------------------------------------------------- integration: checkout -> history (INT)

def test_order_placed_while_logged_in_appears_in_history(client, database_factory):
    """Checkout + Orders + History: the order is linked to the customer and shown."""
    me = create_customer(database_factory, "cara@example.edu")
    login(client, "cara@example.edu")
    csrf = csrf_from(client.get("/"))
    client.post("/cart/items/1", data={"csrf_token": csrf, "quantity": "2"})
    page = client.get("/checkout")
    response = client.post("/checkout", data={
        "csrf_token": csrf_from(page), "submission_token": field_from(page, "submission_token"),
        "name": "Cara", "email": "cara@example.edu", "address": "100 College Avenue",
    })
    confirmation = client.get(response.headers["location"]).get_data(as_text=True)
    assert "View all my orders" in confirmation

    with database_factory() as database:
        order = database.scalar(select(Order))
        assert order.customer_id == me
    history = client.get("/orders").get_data(as_text=True)
    assert f"Order #{order.id}<" in history and "2 items" in history and "$20.00" in history
    assert "100 College Avenue" in client.get(f"/orders/{order.id}").get_data(as_text=True)


def test_guest_order_is_not_attached_to_an_account(client, database_factory):
    """A guest checkout stores no customer, so it appears in no one's history."""
    csrf = csrf_from(client.get("/"))
    client.post("/cart/items/1", data={"csrf_token": csrf})
    page = client.get("/checkout")
    client.post("/checkout", data={
        "csrf_token": csrf_from(page), "submission_token": field_from(page, "submission_token"),
        "name": "Guest", "email": "guest@example.edu", "address": "100 College Avenue",
    })
    with database_factory() as database:
        assert database.scalar(select(Order)).customer_id is None
