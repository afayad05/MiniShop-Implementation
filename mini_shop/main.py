"""Flask routes for the server-rendered customer and admin pages."""

import os
import secrets
from datetime import timedelta
from urllib.parse import urlparse

from flask import (
    Flask,
    abort,
    flash,
    g,
    get_flashed_messages,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from .cart import (
    SESSION_CART_KEY,
    CartError,
    PersistentCart,
    SessionCart,
    merge_guest_cart,
    parse_quantity,
)
from .catalog import SORT_OPTIONS, CatalogCriteria, build_catalog_query
from .checkout import CheckoutError, StockError, place_order
from .database import SessionLocal
from .models import Admin, Category, Customer, Order, Product
from .schemas import CHECKOUT_FIELD_HINTS, CheckoutForm, ProductForm, field_errors


app = Flask(
    __name__,
    template_folder="../templates",
    static_folder="../static",
)
app.config.update(
    SECRET_KEY=os.getenv("SECRET_KEY", "dev-only-change-me"),
    PERMANENT_SESSION_LIFETIME=timedelta(minutes=30),
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=False,  # Change to True when deployed with HTTPS.
)

CHECKOUT_TOKEN_KEY = "checkout_token"
PLACED_ORDERS_KEY = "placed_order_ids"
MAX_REMEMBERED_ORDERS = 20


def get_db():
    """Open one database session for the current web request."""
    if "database" not in g:
        g.database = SessionLocal()
    return g.database


@app.teardown_appcontext
def close_db(error=None):
    database = g.pop("database", None)
    if database is not None:
        database.close()


@app.before_request
def prepare_session():
    session.permanent = True
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)


def get_current_customer():
    """The logged-in, active customer for this request, or None (NFR-SEC-02)."""
    if "current_customer" not in g:
        customer = None
        customer_id = session.get("customer_id")
        if customer_id is not None:
            customer = get_db().get(Customer, customer_id)
            if customer is None or not customer.is_active:
                session.pop("customer_id", None)
                customer = None
        g.current_customer = customer
    return g.current_customer


def get_active_cart():
    """The cart for this request: saved cart when logged in, session cart otherwise."""
    customer = get_current_customer()
    if customer is None:
        return SessionCart(get_db(), session)
    return PersistentCart(get_db(), customer)


@app.context_processor
def shared_page_values():
    messages = [
        {"category": category, "text": text}
        for category, text in get_flashed_messages(with_categories=True)
    ]
    try:
        cart_count = get_active_cart().count()
    except SQLAlchemyError:
        cart_count = 0
    customer = get_current_customer()
    return {
        "csrf_token": session.get("csrf_token", ""),
        "messages": messages,
        "cart_count": cart_count,
        "current_admin": session.get("admin_username"),
        "current_customer": customer,
    }


def check_csrf():
    saved_token = session.get("csrf_token", "")
    submitted_token = request.form.get("csrf_token", "")
    if not saved_token or not secrets.compare_digest(saved_token, submitted_token):
        abort(400, description="Invalid form security token")


def require_admin():
    if "admin_id" not in session:
        flash("Please log in as an administrator.", "danger")
        return redirect(url_for("admin_login"), code=303)
    return None


def find_or_404(model, item_id):
    item = get_db().get(model, item_id)
    if item is None:
        abort(404)
    return item


def redirect_back(default_endpoint="catalog"):
    """Return to the page the form was on, but only within this site."""
    target = request.form.get("next") or request.referrer or ""
    parsed = urlparse(target)
    if target and parsed.netloc in ("", request.host) and parsed.scheme in ("", "http", "https"):
        path = parsed.path or "/"
        if path.startswith("/") and not path.startswith("//"):
            return redirect(path + (f"?{parsed.query}" if parsed.query else ""), code=303)
    return redirect(url_for(default_endpoint), code=303)


@app.route("/api/health")
def health_check():
    return {"status": "ok"}


@app.route("/")
def catalog():
    criteria = CatalogCriteria.from_args(request.args)
    products = get_db().scalars(build_catalog_query(criteria)).all()
    categories = get_db().scalars(select(Category).order_by(Category.name)).all()
    active_category = next((c for c in categories if c.id == criteria.category_id), None)
    return render_template(
        "catalog.html",
        products=products,
        categories=categories,
        criteria=criteria,
        active_category=active_category,
        sort_options=SORT_OPTIONS,
    )


@app.route("/products/<int:product_id>")
def product_detail(product_id):
    product = find_or_404(Product, product_id)
    if not product.is_active:
        abort(404)
    in_cart = get_active_cart().quantity_of(product.id)
    return render_template("product_detail.html", product=product, in_cart=in_cart)


@app.route("/cart/items/<int:product_id>", methods=["POST"])
def add_to_cart(product_id):
    check_csrf()
    product = get_db().get(Product, product_id)
    try:
        quantity = parse_quantity(request.form.get("quantity", "1"))
        get_active_cart().add_item(product, quantity)
        get_db().commit()
    except CartError as error:
        get_db().rollback()
        flash(str(error), "danger")
        return redirect_back()
    except SQLAlchemyError:
        get_db().rollback()
        flash("We could not update your cart. Please try again.", "danger")
        return redirect_back()
    label = f"{quantity} × {product.name}" if quantity > 1 else product.name
    flash(f"Added {label} to your cart.", "success")
    return redirect_back()


@app.route("/cart")
def view_cart():
    cart = get_active_cart()
    lines = cart.lines()
    return render_template(
        "cart.html",
        rows=lines,
        total=cart.total(lines),
        has_problems=any(line.problem for line in lines),
        is_persistent=cart.is_persistent,
    )


@app.route("/cart/items/<int:product_id>/quantity", methods=["POST"])
def update_cart_quantity(product_id):
    check_csrf()
    product = find_or_404(Product, product_id)
    try:
        quantity = parse_quantity(request.form.get("quantity", ""))
        new_quantity = get_active_cart().set_quantity(product, quantity)
        get_db().commit()
    except CartError as error:
        get_db().rollback()
        flash(f"{product.name}: {error}", "danger")
        return redirect(url_for("view_cart"), code=303)
    except SQLAlchemyError:
        get_db().rollback()
        flash("We could not update your cart. Please try again.", "danger")
        return redirect(url_for("view_cart"), code=303)
    if new_quantity == 0:
        flash(f"Removed {product.name} from your cart.", "success")
    else:
        flash(f"Updated {product.name} to {new_quantity}.", "success")
    return redirect(url_for("view_cart"), code=303)


@app.route("/cart/items/<int:product_id>/remove", methods=["POST"])
def remove_from_cart(product_id):
    check_csrf()
    try:
        removed = get_active_cart().remove_item(product_id)
        get_db().commit()
    except SQLAlchemyError:
        get_db().rollback()
        flash("We could not update your cart. Please try again.", "danger")
        return redirect(url_for("view_cart"), code=303)
    if removed:
        flash("Item removed from the cart.", "success")
    else:
        flash("That item was not in your cart.", "warning")
    return redirect(url_for("view_cart"), code=303)


def checkout_defaults():
    customer = get_current_customer()
    if customer is None:
        return {}
    return {
        "name": customer.name,
        "email": customer.email,
        "address": customer.shipping_address or "",
    }


def render_checkout(lines, total, form, errors, status=200):
    token = session.get(CHECKOUT_TOKEN_KEY)
    if not token:
        token = session[CHECKOUT_TOKEN_KEY] = secrets.token_urlsafe(32)
    return (
        render_template(
            "checkout.html",
            rows=lines,
            total=total,
            form=form,
            errors=errors,
            submission_token=token,
        ),
        status,
    )


def remember_order(order):
    placed = [order_id for order_id in session.get(PLACED_ORDERS_KEY, []) if order_id != order.id]
    session[PLACED_ORDERS_KEY] = (placed + [order.id])[-MAX_REMEMBERED_ORDERS:]


@app.route("/checkout")
def checkout_page():
    cart = get_active_cart()
    lines = cart.lines()
    if not lines:
        flash("Your cart is empty.", "danger")
        return redirect(url_for("view_cart"), code=303)
    if any(line.problem for line in lines):
        flash("Some items in your cart need attention before you can check out.", "danger")
        return redirect(url_for("view_cart"), code=303)
    return render_checkout(lines, cart.total(lines), checkout_defaults(), {})


@app.route("/checkout", methods=["POST"])
def submit_checkout():
    check_csrf()
    # The checkout page issues one token per checkout attempt and echoes it in a
    # hidden field. A client that omits the field uses the token issued to its
    # session, so a single attempt can still create at most one order.
    token = request.form.get("submission_token", "") or session.get(CHECKOUT_TOKEN_KEY, "")
    database = get_db()

    # A repeated submission of a form that already created an order shows that
    # order instead of creating another one (FR-ORD-06, UC-04 5a).
    if token:
        existing = database.scalar(select(Order).where(Order.submission_token == token))
        if existing is not None and existing.id in session.get(PLACED_ORDERS_KEY, []):
            return redirect(url_for("order_confirmation", order_id=existing.id), code=303)

    cart = get_active_cart()
    lines = cart.lines()
    if not lines:
        flash("Your cart is empty.", "danger")
        return redirect(url_for("view_cart"), code=303)
    total = cart.total(lines)

    values = {
        "name": request.form.get("name", ""),
        "email": request.form.get("email", ""),
        "address": request.form.get("address", ""),
    }
    try:
        form = CheckoutForm(**values)
    except ValidationError as error:
        return render_checkout(lines, total, values, field_errors(error, CHECKOUT_FIELD_HINTS), 422)

    expected_token = session.get(CHECKOUT_TOKEN_KEY, "")
    if not token or not expected_token or not secrets.compare_digest(token, expected_token):
        session.pop(CHECKOUT_TOKEN_KEY, None)
        flash("Your checkout form was out of date. Please review your order and submit again.", "warning")
        return redirect(url_for("checkout_page"), code=303)

    try:
        order, _created = place_order(database, cart, form, token, get_current_customer())
    except StockError as error:
        for message in error.messages:
            flash(message, "danger")
        flash("Your cart has not changed. Update it and try again.", "warning")
        return redirect(url_for("view_cart"), code=303)
    except CheckoutError as error:
        flash(str(error), "danger")
        return render_checkout(cart.lines(), cart.total(), values, {})

    session.pop(CHECKOUT_TOKEN_KEY, None)
    remember_order(order)
    return redirect(url_for("order_confirmation", order_id=order.id), code=303)


@app.route("/orders/<int:order_id>/confirmation")
def order_confirmation(order_id):
    order = find_or_404(Order, order_id)
    customer = get_current_customer()
    placed_here = order.id in session.get(PLACED_ORDERS_KEY, [])
    owned = customer is not None and order.customer_id == customer.id
    if not (placed_here or owned):
        abort(404)
    return render_template("confirmation.html", order=order)


@app.route("/admin/login")
def admin_login_page():
    return render_template("admin/login.html")


@app.route("/admin/login", methods=["POST"])
def admin_login():
    check_csrf()
    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    admin = get_db().scalar(select(Admin).where(Admin.username == username))
    if admin and admin.check_password(password):
        session.clear()
        session["admin_id"] = admin.id
        session["admin_username"] = admin.username
        flash("Welcome to the admin area.", "success")
        return redirect(url_for("admin_dashboard"), code=303)
    flash("Invalid username or password.", "danger")
    return redirect(url_for("admin_login_page"), code=303)


@app.route("/admin/logout", methods=["POST"])
def admin_logout():
    check_csrf()
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("catalog"), code=303)


@app.route("/admin")
def admin_dashboard():
    login_redirect = require_admin()
    if login_redirect:
        return login_redirect
    products = get_db().scalars(select(Product).order_by(Product.name)).all()
    categories = get_db().scalars(select(Category).order_by(Category.name)).all()
    return render_template(
        "admin/dashboard.html",
        products=products,
        categories=categories,
    )


def product_form_page(product=None, values=None, errors=None):
    categories = get_db().scalars(select(Category).order_by(Category.name)).all()
    return (
        render_template(
            "admin/product_form.html",
            product=product,
            categories=categories,
            form=values or {},
            errors=errors or [],
        ),
        422 if errors else 200,
    )


def validate_product(values):
    try:
        return ProductForm(**values), []
    except ValidationError as error:
        return None, [item["msg"] for item in error.errors()]


def product_form_values():
    return {
        "name": request.form.get("name", ""),
        "description": request.form.get("description", ""),
        "price": request.form.get("price", ""),
        "image_url": request.form.get("image_url", ""),
        "category_id": request.form.get("category_id", ""),
        "stock_quantity": request.form.get("stock_quantity", "0") or "0",
        "is_active": request.form.get("is_active") == "on",
    }


def category_is_valid(category_id):
    return category_id.isdigit() and get_db().get(Category, int(category_id)) is not None


@app.route("/admin/products/new")
def admin_product_new_page():
    return require_admin() or product_form_page()


@app.route("/admin/products/new", methods=["POST"])
def admin_product_new():
    login_redirect = require_admin()
    if login_redirect:
        return login_redirect
    check_csrf()
    values = product_form_values()
    form, errors = validate_product(values)
    if not category_is_valid(values["category_id"]):
        errors.append("Choose an existing category.")
    if errors:
        return product_form_page(values=values, errors=errors)
    get_db().add(Product(**form.model_dump()))
    get_db().commit()
    flash("Product created.", "success")
    return redirect(url_for("admin_dashboard"), code=303)


@app.route("/admin/products/<int:product_id>/edit")
def admin_product_edit_page(product_id):
    return require_admin() or product_form_page(product=find_or_404(Product, product_id))


@app.route("/admin/products/<int:product_id>/edit", methods=["POST"])
def admin_product_edit(product_id):
    login_redirect = require_admin()
    if login_redirect:
        return login_redirect
    check_csrf()
    product = find_or_404(Product, product_id)
    values = product_form_values()
    form, errors = validate_product(values)
    if not category_is_valid(values["category_id"]):
        errors.append("Choose an existing category.")
    if errors:
        return product_form_page(product=product, values=values, errors=errors)
    for field, value in form.model_dump().items():
        setattr(product, field, value)
    get_db().commit()
    flash("Product updated.", "success")
    return redirect(url_for("admin_dashboard"), code=303)


@app.route("/admin/products/<int:product_id>/delete", methods=["POST"])
def admin_product_delete(product_id):
    login_redirect = require_admin()
    if login_redirect:
        return login_redirect
    check_csrf()
    get_db().delete(find_or_404(Product, product_id))
    get_db().commit()
    flash("Product deleted.", "success")
    return redirect(url_for("admin_dashboard"), code=303)


@app.route("/admin/categories", methods=["POST"])
def admin_category_new():
    login_redirect = require_admin()
    if login_redirect:
        return login_redirect
    check_csrf()
    clean_name = request.form.get("name", "").strip()
    existing = get_db().scalar(select(Category).where(Category.name == clean_name))
    if not clean_name:
        flash("Category name is required.", "danger")
    elif existing:
        flash("That category already exists.", "danger")
    else:
        get_db().add(Category(name=clean_name))
        get_db().commit()
        flash("Category created.", "success")
    return redirect(url_for("admin_dashboard"), code=303)


@app.route("/admin/categories/<int:category_id>/rename", methods=["POST"])
def admin_category_rename(category_id):
    login_redirect = require_admin()
    if login_redirect:
        return login_redirect
    check_csrf()
    category = find_or_404(Category, category_id)
    clean_name = request.form.get("name", "").strip()
    duplicate = get_db().scalar(
        select(Category).where(Category.name == clean_name, Category.id != category.id)
    )
    if not clean_name or duplicate:
        flash("Enter a unique category name.", "danger")
    else:
        category.name = clean_name
        get_db().commit()
        flash("Category renamed.", "success")
    return redirect(url_for("admin_dashboard"), code=303)


@app.route("/admin/categories/<int:category_id>/delete", methods=["POST"])
def admin_category_delete(category_id):
    login_redirect = require_admin()
    if login_redirect:
        return login_redirect
    check_csrf()
    category = find_or_404(Category, category_id)
    if category.products:
        flash("Move or delete this category's products first.", "danger")
    else:
        get_db().delete(category)
        get_db().commit()
        flash("Category deleted.", "success")
    return redirect(url_for("admin_dashboard"), code=303)


@app.errorhandler(400)
def bad_request(error):
    # Most 400s are a failed CSRF check: a stale form after the 30-minute session
    # expiry, or a forged cross-site request (NFR-SEC-03, UC-04 4b). Nothing was changed.
    return render_template("400.html"), 400


@app.errorhandler(404)
def not_found(error):
    return render_template("404.html"), 404
