"""Browser checks: responsive layout (NFR-UX-01) and full page load time (NFR-PERF-01).

These run the real application on a local test server and open it in a real
browser (Microsoft Edge or Google Chrome, driven by Playwright), because layout
and load time can only be measured where the page is actually rendered.

NFR-UX-01 verification criterion, checked at 360, 768 and 1366 px for the
catalog, cart, customer account and administrator pages:
  * no unintended horizontal overflow (the page is never wider than the screen;
    admin tables that scroll inside their own container are intended),
  * no overlapping interactive elements, and
  * the page's primary actions remain accessible (visible, not covered by
    anything, and clickable).

Requirements: ``pip install -r requirements.txt`` (includes Playwright) and Edge
or Chrome installed. Without a browser the tests are skipped with an explanation.
The page styles come from the Tailwind CDN, so an internet connection is needed.

Set SCREENSHOT_DIR to a folder to also save a full-page screenshot of every
page at every width, e.g. for the test report.
"""

import os
import threading
from pathlib import Path

import pytest

sync_api = pytest.importorskip(
    "playwright.sync_api", reason="Playwright not installed: run pip install -r requirements.txt"
)

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from werkzeug.serving import make_server  # noqa: E402

import mini_shop.helpers as helpers_module  # noqa: E402
import mini_shop.main as main_module  # noqa: E402
from mini_shop.cart import PersistentCart  # noqa: E402
from mini_shop.database import Base  # noqa: E402
from mini_shop.models import Admin, Category, Customer, Order, OrderItem, Product, Wishlist  # noqa: E402


WIDTHS = (360, 768, 1366)  # phone, tablet, laptop (NFR-UX-01, Task 9.8)
HEIGHT = 800
PASSWORD = "correct-horse-1"
CATALOG_SIZE = 100


# ---------------------------------------------------------------- test server with realistic data

def populate(factory):
    """100 products (NFR-PERF-01's test catalog), with realistic long names, plus a
    customer who has a saved cart, a wishlist item and a past order."""
    with factory() as database:
        categories = [Category(name=n) for n in ("Books", "Home & Kitchen", "Technology")]
        database.add_all(categories)
        database.flush()
        names = [
            "Ergonomic Adjustable Standing Desk Converter with Keyboard Tray",
            "Python Pocket Guide",
            "Stainless Steel Insulated Water Bottle (32 oz)",
        ]
        for number in range(1, CATALOG_SIZE + 1):
            name = names[number - 1] if number <= len(names) else f"Catalog Item {number:03d}"
            database.add(Product(
                name=name, description=f"Description for {name}, long enough to wrap onto a second line.",
                price=f"{number % 50 + 1}.99", stock_quantity=0 if number == 4 else 10,
                category=categories[number % 3],
            ))
        admin = Admin(username="admin")
        admin.set_password("test-password")
        customer = Customer.create_account("Cara Customer", "cara@example.edu", PASSWORD,
                                           "100 College Avenue, Dearborn, MI 48128")
        database.add_all([admin, customer])
        database.flush()
        first, second = database.get(Product, 1), database.get(Product, 2)
        PersistentCart(database, customer).add_item(second, 1)
        wishlist = Wishlist(customer_id=customer.id)
        wishlist.add_product(first)
        database.add(wishlist)
        order = Order(customer_id=customer.id, customer_name=customer.name, email=customer.email,
                      shipping_address=customer.shipping_address, total="45.97", submission_token="browser-test")
        order.items += [OrderItem(product_id=1, product_name=first.name, quantity=2, unit_price="1.99"),
                        OrderItem(product_id=2, product_name=second.name, quantity=1, unit_price="2.99")]
        database.add(order)
        database.commit()


@pytest.fixture(scope="module")
def live_server(tmp_path_factory):
    engine = create_engine(f"sqlite:///{tmp_path_factory.mktemp('browser') / 'test.db'}",
                           connect_args={"check_same_thread": False})
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    Base.metadata.create_all(engine)
    populate(factory)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(helpers_module, "SessionLocal", factory)
        main_module.app.config.update(TESTING=True, SECRET_KEY="test-secret-key")
        server = make_server("127.0.0.1", 0, main_module.app, threaded=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        yield f"http://127.0.0.1:{server.server_port}"
        server.shutdown()
        thread.join()
    engine.dispose()


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as playwright:
        launched = None
        for options in ({"channel": "msedge"}, {"channel": "chrome"}, {}):
            try:
                launched = playwright.chromium.launch(**options)
                break
            except sync_api.Error:
                continue
        if launched is None:
            pytest.skip("No browser found: install Microsoft Edge or Google Chrome, "
                        "or run: python -m playwright install chromium")
        yield launched
        launched.close()


def open_page(browser, base_url, width):
    context = browser.new_context(viewport={"width": width, "height": HEIGHT})
    page = context.new_page()
    page.set_default_timeout(10_000)
    return context, page


def wait_for_styles(page):
    """The Tailwind CDN script styles the page in the browser; layout is only meaningful once it has."""
    try:
        page.wait_for_function(
            "getComputedStyle(document.querySelector('header')).backgroundColor !== 'rgba(0, 0, 0, 0)'",
            timeout=15_000,
        )
    except sync_api.TimeoutError:
        pytest.skip("Tailwind CSS did not load from the CDN (no internet connection?)")


def log_in(page, base_url, role):
    if role == "customer":
        page.goto(f"{base_url}/login")
        page.fill("input[name=email]", "cara@example.edu")
        page.fill("input[name=password]", PASSWORD)
    elif role == "admin":
        page.goto(f"{base_url}/admin/login")
        page.fill("input[name=username]", "admin")
        page.fill("input[name=password]", "test-password")
    else:
        return
    page.get_by_role("button", name="Log in", exact=True).click()
    page.wait_for_load_state()


# ---------------------------------------------------------------- the three NFR-UX-01 checks

def horizontal_overflow(page):
    """Pixels the page is wider than the screen (0 means no horizontal scrolling)."""
    return page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")


OVERLAPS_JS = """
() => {
  const visible = [...document.querySelectorAll('a, button, input:not([type=hidden]), select, textarea, summary')]
    // checkVisibility() is the browser's own test; it also excludes the contents of a
    // closed <details> menu, which stay laid out but are not shown.
    .filter(el => el.checkVisibility({checkOpacity: true, checkVisibilityCSS: true}))
    .map(el => ({el, r: el.getBoundingClientRect()}))
    .filter(({r}) => r.width > 0 && r.height > 0);
  const label = el => (el.innerText || el.value || el.name || el.tagName).trim().slice(0, 40);
  const found = [];
  for (let i = 0; i < visible.length; i++) {
    for (let j = i + 1; j < visible.length; j++) {
      const a = visible[i], b = visible[j];
      if (a.el.contains(b.el) || b.el.contains(a.el)) continue;
      const w = Math.min(a.r.right, b.r.right) - Math.max(a.r.left, b.r.left);
      const h = Math.min(a.r.bottom, b.r.bottom) - Math.max(a.r.top, b.r.top);
      if (w > 2 && h > 2) found.push(`"${label(a.el)}" overlaps "${label(b.el)}"`);
    }
  }
  return found;
}
"""


def overlapping_elements(page):
    return page.evaluate(OVERLAPS_JS)


def check_primary_action(page, role, name, width):
    """Visible, inside the screen once scrolled to, not covered by anything, and clickable."""
    action = page.get_by_role(role, name=name).first
    action.click(trial=True)  # Playwright's actionability check: visible, enabled, receives the click
    box = action.bounding_box()
    assert box is not None
    assert box["x"] >= -1 and box["x"] + box["width"] <= width + 1, \
        f"{role} '{name}' is cut off at {width}px: {box}"


# Pages and their primary actions, per role (catalog, cart, account and admin pages).
PAGES = {
    "guest": [
        ("/", [("button", "Apply"), ("button", "Add to cart")]),
        ("/?q=desk&sort=price_desc", [("link", "Clear")]),
        ("/products/1", [("button", "Add to cart"), ("button", "Add to wishlist")]),
        ("/cart", [("link", "Browse products")]),
        ("/login", [("button", "Log in")]),
        ("/register", [("button", "Create account")]),
    ],
    "customer": [
        ("/cart", [("button", "Update"), ("button", "Remove"), ("link", "Checkout")]),
        ("/checkout", [("button", "Place mock order")]),
        ("/profile", [("link", "Edit profile")]),
        ("/profile/edit", [("button", "Save changes")]),
        ("/orders", [("link", "Details")]),
        ("/orders/1", [("link", "Back to my orders")]),
        ("/wishlist", [("button", "Add to cart"), ("button", "Remove")]),
    ],
    "admin": [
        ("/admin", [("link", "Add product"), ("link", "Edit"), ("button", "Add")]),
        ("/admin/products/1/edit", [("button", "Save")]),
        ("/admin/customers", [("link", "Create customer"), ("link", "Manage")]),
        ("/admin/customers/1", [("button", "Save changes"), ("link", "Disable account")]),
        ("/admin/orders", [("link", "View")]),
        ("/admin/orders/1", [("button", "Update status")]),
    ],
}

SCREENSHOT_DIR = os.getenv("SCREENSHOT_DIR")


@pytest.mark.parametrize("width", WIDTHS)
@pytest.mark.parametrize("role", list(PAGES))
def test_pages_are_responsive(browser, live_server, role, width):
    """NFR-UX-01 / PB-036: every listed page at every width, for each kind of user."""
    context, page = open_page(browser, live_server, width)
    try:
        log_in(page, live_server, role)
        problems = []
        for path, actions in PAGES[role]:
            page.goto(f"{live_server}{path}")
            wait_for_styles(page)
            overflow = horizontal_overflow(page)
            if overflow > 0:
                problems.append(f"{path}: page is {overflow}px wider than the {width}px screen")
            problems += [f"{path}: {item}" for item in overlapping_elements(page)]
            for action_role, name in actions:
                try:
                    check_primary_action(page, action_role, name, width)
                except (AssertionError, sync_api.Error) as error:
                    problems.append(f"{path}: {action_role} '{name}' not accessible: {str(error).splitlines()[0]}")
            if SCREENSHOT_DIR:
                folder = Path(SCREENSHOT_DIR)
                folder.mkdir(parents=True, exist_ok=True)
                slug = path.strip("/").replace("/", "_").replace("?", "_").replace("&", "_") or "catalog"
                page.screenshot(path=str(folder / f"{width}px_{role}_{slug}.png"), full_page=True)
        assert problems == [], f"{role} at {width}px:\n" + "\n".join(problems)
    finally:
        context.close()


@pytest.mark.parametrize("width", WIDTHS)
def test_navigation_is_usable_at_every_width(browser, live_server, width):
    """Narrow screens use a Menu button; wider screens show the links directly."""
    context, page = open_page(browser, live_server, width)
    try:
        page.goto(live_server)
        wait_for_styles(page)
        cart_link = page.get_by_role("link", name="Cart (").locator("visible=true")
        if width < 768:
            assert cart_link.count() == 0, "links should be inside the Menu on a narrow screen"
            page.get_by_text("Menu", exact=True).click()
        cart_link.first.click(trial=True)
        assert horizontal_overflow(page) <= 0
    finally:
        context.close()


def test_catalog_with_100_products_loads_within_two_seconds_in_the_browser(browser, live_server):
    """NFR-PERF-01 / PB-044, end to end: a first visit with an empty cache, so the
    Tailwind download is included, measured to the browser's load event."""
    context, page = open_page(browser, live_server, 1366)
    try:
        page.goto(live_server, wait_until="load")
        wait_for_styles(page)
        assert page.locator("article").count() == CATALOG_SIZE
        load_ms = page.evaluate(
            "performance.getEntriesByType('navigation')[0].loadEventEnd")
        assert load_ms < 2000, f"catalog took {load_ms:.0f} ms to load"
    finally:
        context.close()
