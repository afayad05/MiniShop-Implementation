"""Administrator order management (FR-ADM-07, FR-ADM-08, UC-16, UC-17, STM-01, SD-07)."""

from datetime import UTC, datetime, timedelta
from itertools import product as all_pairs

import pytest
from sqlalchemy import select

from mini_shop.models import Customer, Order, OrderItem, OrderStatus, OrderStatusError, Product
from conftest import csrf_from, field_from


PENDING, PROCESSING, SHIPPED, DELIVERED, CANCELLED = OrderStatus.ALL

# STM-01, read straight off the diagram.
STM_01_ARROWS = {
    (PENDING, PROCESSING),    # Administrator begins fulfillment
    (PENDING, CANCELLED),     # Cancel order
    (PROCESSING, SHIPPED),    # Dispatch order
    (PROCESSING, CANCELLED),  # Cancel before shipment
    (SHIPPED, DELIVERED),     # Delivery confirmed
}


def make_order(database, status=PENDING, quantity=2, customer_id=None, placed=None, token="tok"):
    order = Order(customer_id=customer_id, customer_name="Cara Customer", email="cara@example.edu",
                  shipping_address="12 Campus Drive, Dearborn", total="20.00", status=status,
                  submission_token=token, created_at=placed or datetime.now(UTC))
    order.items.append(OrderItem(product_id=1, product_name="Test Product", quantity=quantity, unit_price="10.00"))
    database.add(order)
    database.commit()
    return order.id


def admin_login(client):
    csrf = csrf_from(client.get("/admin/login"))
    client.post("/admin/login", data={"csrf_token": csrf, "username": "admin", "password": "test-password"})


def set_status(client, order_id, status):
    csrf = csrf_from(client.get(f"/admin/orders/{order_id}"))
    return client.post(f"/admin/orders/{order_id}/status", data={"csrf_token": csrf, "status": status},
                       follow_redirects=True)


def status_of(database_factory, order_id):
    with database_factory() as database:
        return database.get(Order, order_id).status


# ---------------------------------------------------------------- STM-01 unit tests

@pytest.mark.parametrize("current, target", list(all_pairs(OrderStatus.ALL, repeat=2)))
def test_every_transition_matches_stm01(current, target):
    """All 25 (from, to) pairs: allowed exactly when STM-01 draws an arrow."""
    order = Order(status=current)
    assert order.can_transition_to(target) == ((current, target) in STM_01_ARROWS)


def test_delivered_and_cancelled_are_final():
    """STM-01 notes: final states."""
    for status in (DELIVERED, CANCELLED):
        order = Order(status=status)
        assert order.is_final and order.allowed_next_statuses() == ()


def test_update_status_rejects_a_disallowed_change_and_keeps_the_status():
    """UC-17 3a: e.g. a delivered order cannot go back to pending."""
    order = Order(id=7, status=DELIVERED)
    with pytest.raises(OrderStatusError, match="Delivered, which is final"):
        order.update_status(PENDING)
    assert order.status == DELIVERED


def test_update_status_rejects_skipping_a_step():
    order = Order(id=7, status=PENDING)
    with pytest.raises(OrderStatusError, match="can only move to Processing or Cancelled"):
        order.update_status(SHIPPED)


def test_update_status_rejects_unknown_values():
    with pytest.raises(OrderStatusError, match="not an order status"):
        Order(status=PENDING).update_status("Lost")


def test_update_status_records_when_it_changed(database_factory):
    with database_factory() as database:
        order_id = make_order(database, placed=datetime.now(UTC) - timedelta(days=2))
        order = database.get(Order, order_id)
        order.status_updated_at = datetime.now(UTC) - timedelta(days=2)
        before = order.status_updated_at
        order.update_status(PROCESSING)
        assert order.status == PROCESSING and order.status_updated_at > before


def test_cancelling_returns_items_to_stock(database_factory):
    """Checkout took the units out of stock; cancelling puts them back (CD-01 restore_stock)."""
    with database_factory() as database:
        order = database.get(Order, make_order(database, quantity=2))
        order.update_status(CANCELLED)
        database.commit()
        assert database.get(Product, 1).stock_quantity == 7  # 5 + 2


def test_cancelling_after_the_product_was_deleted_still_works(database_factory):
    with database_factory() as database:
        order_id = make_order(database)
        database.delete(database.get(Product, 1))
        database.commit()
        order = database.get(Order, order_id)
        order.update_status(CANCELLED)
        database.commit()
        assert order.status == CANCELLED


# ---------------------------------------------------------------- order list (FR-ADM-07, UC-16)

def test_order_list_shows_all_orders_newest_first(client, database_factory):
    """UC-16 steps 1-3: guest and registered orders alike."""
    with database_factory() as database:
        customer = Customer.create_account("Reg Customer", "reg@example.edu", "a-long-password")
        database.add(customer)
        database.flush()
        old = make_order(database, placed=datetime(2026, 11, 1, tzinfo=UTC), token="a")
        new = make_order(database, customer_id=customer.id, placed=datetime(2026, 11, 20, tzinfo=UTC), token="b")
    admin_login(client)
    html = client.get("/admin/orders").get_data(as_text=True)
    assert html.index(f"#{new}<") < html.index(f"#{old}<")
    assert "Guest" in html and "Registered" in html
    assert f'href="/admin/orders/{old}"' in html


def test_empty_order_list(client):
    """UC-16 3a"""
    admin_login(client)
    assert "No orders yet." in client.get("/admin/orders").get_data(as_text=True)


# ---------------------------------------------------------------- order details (FR-ADM-07, UC-16 steps 4-5)

def test_order_details_offer_only_the_allowed_next_statuses(client, database_factory):
    with database_factory() as database:
        order_id = make_order(database, status=PROCESSING)
    admin_login(client)
    html = client.get(f"/admin/orders/{order_id}").get_data(as_text=True)
    assert "Test Product" in html and "12 Campus Drive, Dearborn" in html and "Guest checkout" in html
    options = [status for status in OrderStatus.ALL if f'<option value="{status}">' in html]
    assert options == [SHIPPED, CANCELLED]


def test_final_order_shows_no_status_form(client, database_factory):
    with database_factory() as database:
        order_id = make_order(database, status=DELIVERED)
    admin_login(client)
    html = client.get(f"/admin/orders/{order_id}").get_data(as_text=True)
    assert 'data-testid="final-status"' in html and f"/admin/orders/{order_id}/status" not in html


def test_unknown_order_is_404(client):
    admin_login(client)
    assert client.get("/admin/orders/999").status_code == 404


# ---------------------------------------------------------------- status updates (FR-ADM-08, UC-17)

def test_admin_moves_an_order_through_fulfillment(client, database_factory):
    """UC-17 main scenario along STM-01's happy path."""
    with database_factory() as database:
        order_id = make_order(database)
    admin_login(client)
    for previous, new in [(PENDING, PROCESSING), (PROCESSING, SHIPPED), (SHIPPED, DELIVERED)]:
        html = set_status(client, order_id, new).get_data(as_text=True)
        assert f"Order #{order_id} changed from {previous} to {new}." in html
        assert status_of(database_factory, order_id) == new


def test_disallowed_change_is_rejected_with_a_message(client, database_factory):
    """UC-17 3a: e.g. a request crafted to move a delivered order back to pending."""
    with database_factory() as database:
        order_id = make_order(database, status=DELIVERED)
    admin_login(client)
    html = set_status(client, order_id, PENDING).get_data(as_text=True)
    assert "which is final; its status cannot change" in html
    assert status_of(database_factory, order_id) == DELIVERED


def test_skipping_a_step_is_rejected(client, database_factory):
    with database_factory() as database:
        order_id = make_order(database)
    admin_login(client)
    html = set_status(client, order_id, DELIVERED).get_data(as_text=True)
    assert "cannot go from Pending to Delivered" in html
    assert status_of(database_factory, order_id) == PENDING


def test_cancel_from_the_admin_page_restores_stock(client, database_factory):
    with database_factory() as database:
        order_id = make_order(database, quantity=3)
    admin_login(client)
    html = set_status(client, order_id, CANCELLED).get_data(as_text=True)
    assert "Its items were returned to stock." in html
    with database_factory() as database:
        assert database.get(Product, 1).stock_quantity == 8


def test_status_change_requires_csrf(client, database_factory):
    """NFR-SEC-03"""
    with database_factory() as database:
        order_id = make_order(database)
    admin_login(client)
    assert client.post(f"/admin/orders/{order_id}/status", data={"status": PROCESSING}).status_code == 400
    assert status_of(database_factory, order_id) == PENDING


# ---------------------------------------------------------------- integration: admin status -> customer view

def test_customer_sees_the_status_the_admin_set(client, database_factory, app_client_factory):
    """Checkout -> admin order management -> customer order history."""
    with database_factory() as database:
        customer = Customer.create_account("Cara Customer", "cara@example.edu", "a-long-password")
        database.add(customer)
        database.commit()

    shopper = app_client_factory()
    csrf = csrf_from(shopper.get("/login"))
    shopper.post("/login", data={"csrf_token": csrf, "email": "cara@example.edu", "password": "a-long-password"})
    shopper.post("/cart/items/1", data={"csrf_token": csrf_from(shopper.get("/")), "quantity": "1"})
    page = shopper.get("/checkout")
    shopper.post("/checkout", data={"csrf_token": csrf_from(page), "submission_token": field_from(page, "submission_token"),
                                    "name": "Cara", "email": "cara@example.edu", "address": "100 College Avenue"})
    with database_factory() as database:
        order_id = database.scalar(select(Order.id))

    admin_login(client)
    set_status(client, order_id, PROCESSING)
    assert "Processing" in shopper.get(f"/orders/{order_id}").get_data(as_text=True)
    assert "Processing" in shopper.get("/orders").get_data(as_text=True)
