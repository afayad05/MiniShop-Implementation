"""Shared fixtures: a throwaway SQLite database per test and a Flask test client."""

import re

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import mini_shop.helpers as helpers_module
import mini_shop.main as main_module
from mini_shop.database import Base
from mini_shop.models import Admin, Category, Product


@pytest.fixture()
def database_factory(tmp_path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'test.db'}",
        connect_args={"check_same_thread": False},
    )
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    Base.metadata.create_all(engine)
    with factory() as database:
        category = Category(name="Test")
        database.add(category)
        database.flush()
        # Products need stock to be purchasable (FR-CRT-04); id 1 is used by many tests.
        database.add(
            Product(
                name="Test Product",
                description="Example",
                price="10.00",
                stock_quantity=5,
                category=category,
            )
        )
        admin = Admin(username="admin")
        admin.set_password("test-password")
        database.add(admin)
        database.commit()
    yield factory
    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture()
def client(database_factory, monkeypatch):
    monkeypatch.setattr(helpers_module, "SessionLocal", database_factory)
    main_module.app.config.update(TESTING=True, SECRET_KEY="test-secret-key")
    # Not used as a context manager on purpose: "with app.test_client()" keeps the
    # last request's app context (and its ``g``) alive, and a second test client
    # would then reuse it. Every request must start clean, as it does in production.
    yield main_module.app.test_client()


@pytest.fixture()
def app_client_factory(client):
    """Make extra browsers (each with its own cookies) using the same test database.

    Useful when one user's action must affect another user's session, such as an
    administrator disabling a customer who is logged in elsewhere.
    """
    return main_module.app.test_client


def field_from(response, name):
    """Value of a hidden form field such as csrf_token or submission_token."""
    html = response.get_data(as_text=True)
    match = re.search(rf'name="{name}" value="([^"]+)"', html)
    assert match is not None, f"{name} not found in page"
    return match.group(1)


def csrf_from(response):
    return field_from(response, "csrf_token")
