"""Wishlist (FR-WSH-01 to FR-WSH-03, UC-12, SD-06)."""

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from mini_shop.models import Category, Customer, Product, Wishlist, WishlistError, WishlistItem
from conftest import csrf_from


PASSWORD = "correct-horse-1"


def create_customer(database_factory, email="cara@example.edu"):
    with database_factory() as database:
        customer = Customer.create_account("Cara Customer", email, PASSWORD)
        database.add(customer)
        database.commit()
        return customer.id


def login(client, email="cara@example.edu", next_path=None):
    csrf = csrf_from(client.get("/login"))
    data = {"csrf_token": csrf, "email": email, "password": PASSWORD}
    if next_path:
        data["next"] = next_path
    return client.post("/login", data=data)


def add_product(database_factory, name, stock=3, active=True):
    with database_factory() as database:
        product = Product(name=name, description="", price="7.25", stock_quantity=stock,
                          is_active=active, category=database.get(Category, 1))
        database.add(product)
        database.commit()
        return product.id


def wishlist_add(client, product_id, from_page=None):
    """Submit Add to wishlist as if from ``from_page`` (the product page by default)."""
    page = from_page or f"/products/{product_id}"
    csrf = csrf_from(client.get("/"))
    return client.post("/wishlist/add", data={"csrf_token": csrf, "product_id": str(product_id)},
                       headers={"Referer": f"http://localhost{page}"})


def wishlist_remove(client, product_id):
    csrf = csrf_from(client.get("/wishlist"))
    return client.post("/wishlist/remove", data={"csrf_token": csrf, "product_id": str(product_id)},
                       follow_redirects=True)


def saved_names(database_factory, customer_id):
    with database_factory() as database:
        wishlist = database.scalar(select(Wishlist).where(Wishlist.customer_id == customer_id))
        return [item.product.name for item in wishlist.items] if wishlist else []


# ---------------------------------------------------------------- model (CD-01)

def test_wishlist_model_add_contains_remove(database_factory):
    """Unit: CD-01 Wishlist.add_product / contains / remove_product."""
    with database_factory() as database:
        product = database.get(Product, 1)
        wishlist = Wishlist()
        wishlist.add_product(product)
        assert wishlist.contains(product)
        with pytest.raises(WishlistError, match="already on your wishlist"):
            wishlist.add_product(product)
        assert wishlist.remove_product(product.id) is True
        assert wishlist.remove_product(product.id) is False
        assert not wishlist.contains(product)


def test_wishlist_model_refuses_unavailable_products(database_factory):
    """Unit: FR-WSH-01 'available products'."""
    with database_factory() as database:
        product = database.get(Product, 1)
        product.stock_quantity = 0
        with pytest.raises(WishlistError, match="not available"):
            Wishlist().add_product(product)


def test_database_allows_each_product_once_per_wishlist(database_factory):
    """ER-01 UNIQUE (wishlist_id, product_id)."""
    customer_id = create_customer(database_factory)
    with database_factory() as database:
        wishlist = Wishlist(customer_id=customer_id)
        database.add(wishlist)
        database.flush()
        database.add_all([WishlistItem(wishlist_id=wishlist.id, product_id=1),
                          WishlistItem(wishlist_id=wishlist.id, product_id=1)])
        with pytest.raises(IntegrityError):
            database.commit()


# ---------------------------------------------------------------- add (UC-12 steps 1-3)

def test_guest_is_asked_to_log_in_and_returned_to_the_product(client, database_factory):
    """UC-12 1a: nothing is saved; after login the guest is back on the product page."""
    create_customer(database_factory)
    response = wishlist_add(client, 1)
    assert response.status_code == 303
    assert response.headers["location"] == "/login?next=/products/1"
    after_login = login(client, next_path="/products/1")
    assert after_login.headers["location"] == "/products/1"


def test_add_available_product(client, database_factory):
    """FR-WSH-01, UC-12 steps 2-3"""
    customer_id = create_customer(database_factory)
    login(client)
    response = wishlist_add(client, 1)
    assert response.headers["location"] == "/products/1"
    html = client.get("/products/1").get_data(as_text=True)
    assert "Saved Test Product to your wishlist." in html
    assert "On your wishlist" in html and "Add to wishlist" not in html
    assert saved_names(database_factory, customer_id) == ["Test Product"]


def test_adding_twice_keeps_one_entry(client, database_factory):
    """UC-12 2a"""
    customer_id = create_customer(database_factory)
    login(client)
    wishlist_add(client, 1)
    wishlist_add(client, 1)
    assert "Test Product is already on your wishlist." in client.get("/products/1").get_data(as_text=True)
    assert saved_names(database_factory, customer_id) == ["Test Product"]


@pytest.mark.parametrize("kind", ["out of stock", "hidden", "missing"])
def test_unavailable_products_cannot_be_added(client, database_factory, kind):
    """FR-WSH-01 / SD-06 "Product unavailable"."""
    customer_id = create_customer(database_factory)
    product_id = {
        "out of stock": lambda: add_product(database_factory, "Sold Out", stock=0),
        "hidden": lambda: add_product(database_factory, "Hidden", active=False),
        "missing": lambda: 9999,
    }[kind]()
    login(client)
    response = wishlist_add(client, product_id, from_page="/")
    html = client.get(response.headers["location"]).get_data(as_text=True)
    assert "cannot be added to your wishlist" in html
    assert saved_names(database_factory, customer_id) == []


def test_add_requires_csrf(client, database_factory):
    """NFR-SEC-03"""
    customer_id = create_customer(database_factory)
    login(client)
    assert client.post("/wishlist/add", data={"product_id": "1"}).status_code == 400
    assert saved_names(database_factory, customer_id) == []


# ---------------------------------------------------------------- view (UC-12 steps 4-5)

def test_view_requires_login(client):
    response = client.get("/wishlist")
    assert response.status_code == 303 and response.headers["location"] == "/login?next=/wishlist"


def test_empty_wishlist_message(client, database_factory):
    """UC-12 5a"""
    create_customer(database_factory)
    login(client)
    assert "Your wishlist is empty." in client.get("/wishlist").get_data(as_text=True)


def test_view_shows_title_price_and_marks_unavailable(client, database_factory):
    """FR-WSH-03, UC-12 step 5 and 5b."""
    create_customer(database_factory)
    lamp = add_product(database_factory, "Study Lamp")
    login(client)
    wishlist_add(client, 1)
    wishlist_add(client, lamp)
    with database_factory() as database:
        database.get(Product, lamp).stock_quantity = 0
        database.commit()
    html = client.get("/wishlist").get_data(as_text=True)
    assert "Test Product" in html and "$10.00" in html
    assert "Study Lamp" in html and "$7.25" in html
    assert html.count('data-testid="unavailable"') == 1
    assert html.index("Study Lamp") < html.index('data-testid="unavailable"')


def test_wishlists_are_private(client, database_factory):
    """Each customer sees only their own wishlist."""
    create_customer(database_factory)
    create_customer(database_factory, "dev@example.edu")
    login(client)
    wishlist_add(client, 1)
    client.post("/logout", data={"csrf_token": csrf_from(client.get("/"))})
    login(client, "dev@example.edu")
    assert "Your wishlist is empty." in client.get("/wishlist").get_data(as_text=True)


# ---------------------------------------------------------------- remove (UC-12 steps 6-7)

def test_remove_from_wishlist(client, database_factory):
    """FR-WSH-02"""
    customer_id = create_customer(database_factory)
    login(client)
    wishlist_add(client, 1)
    html = wishlist_remove(client, 1).get_data(as_text=True)
    assert "Removed from your wishlist." in html and "Your wishlist is empty." in html
    assert saved_names(database_factory, customer_id) == []


def test_removing_something_not_saved_is_harmless(client, database_factory):
    create_customer(database_factory)
    login(client)
    assert "That product was not on your wishlist." in wishlist_remove(client, 1).get_data(as_text=True)


# ---------------------------------------------------------------- integration

def test_wishlist_item_can_be_added_to_cart(client, database_factory):
    """Product catalog -> wishlist -> cart."""
    create_customer(database_factory)
    login(client)
    wishlist_add(client, 1)
    csrf = csrf_from(client.get("/wishlist"))
    client.post("/cart/items/1", data={"csrf_token": csrf, "quantity": "1"})
    assert "Total: <strong>$10.00</strong>" in client.get("/cart").get_data(as_text=True)


def test_deleted_product_disappears_from_wishlists(client, database_factory):
    """ER-01 wishlist_item.product_id ON DELETE CASCADE."""
    customer_id = create_customer(database_factory)
    login(client)
    wishlist_add(client, 1)
    with database_factory() as database:
        database.delete(database.get(Product, 1))
        database.commit()
        assert database.scalar(select(func.count(WishlistItem.id))) == 0
    assert saved_names(database_factory, customer_id) == []
