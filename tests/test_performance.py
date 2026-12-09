"""NFR-PERF-01: the catalog loads within two seconds with 100 products and one active user.

This measures the server side: the time for the application to query the
catalog and render the complete page. The full in-browser load, including
the Tailwind stylesheet, is measured in tests/test_browser.py.
"""

import time

from sqlalchemy import select

from mini_shop.models import Category, Product


CATALOG_SIZE = 100
LIMIT_SECONDS = 2.0


def fill_catalog(database_factory):
    """The defined test catalog: 100 active products across three categories."""
    with database_factory() as database:
        categories = [database.scalar(select(Category))] + [Category(name=n) for n in ("Books", "Home")]
        database.add_all(categories[1:])
        database.flush()
        existing = database.scalar(select(Product).limit(1))
        existing.name = "Catalog Item 001"
        database.add_all(
            Product(
                name=f"Catalog Item {number:03d}",
                description=f"Description for catalog item number {number}.",
                price=f"{number % 50 + 1}.99",
                stock_quantity=10,
                category=categories[number % 3],
            )
            for number in range(2, CATALOG_SIZE + 1)
        )
        database.commit()


def timed_get(client, url):
    start = time.perf_counter()
    response = client.get(url)
    return response, time.perf_counter() - start


def test_catalog_with_100_products_loads_within_two_seconds(client, database_factory):
    """NFR-PERF-01 / PB-044 / TC-CAT-05. The first (cold) request counts too."""
    fill_catalog(database_factory)
    timings = []
    for _ in range(5):
        response, seconds = timed_get(client, "/")
        assert response.status_code == 200
        timings.append(seconds)
    html = response.get_data(as_text=True)
    assert html.count('href="/products/') // 2 == CATALOG_SIZE, "every product must be on the page"
    assert max(timings) < LIMIT_SECONDS, f"slowest catalog load {max(timings):.3f}s (all: {timings})"


def test_filtered_and_sorted_catalog_also_loads_within_two_seconds(client, database_factory):
    """NFR-PERF-01 applies to UC-02 as well: search, filter and sort together."""
    fill_catalog(database_factory)
    response, seconds = timed_get(client, "/?q=item&category=1&sort=price_desc")
    assert response.status_code == 200
    assert seconds < LIMIT_SECONDS, f"filtered catalog load {seconds:.3f}s"
