"""Admin blueprint: authentication, products, categories (UC-13, UC-14).

Every route under /admin requires an administrator session except the login
page and logout (UC-13, SD-07 "Verify administrator session").
"""

from flask import Blueprint, flash, redirect, render_template, request, session, url_for
from pydantic import ValidationError
from sqlalchemy import select

from ..helpers import check_csrf, find_or_404, get_db, require_admin
from ..models import Admin, Category, Product
from ..schemas import ProductForm


bp = Blueprint("admin", __name__, url_prefix="/admin")

PUBLIC_ENDPOINTS = {"admin.login_page", "admin.login", "admin.logout"}


@bp.before_request
def require_admin_session():
    if request.endpoint not in PUBLIC_ENDPOINTS:
        return require_admin()
    return None


def back_to_dashboard():
    return redirect(url_for("admin.dashboard"), code=303)


# ---------------------------------------------------------------- authentication (UC-13)

@bp.route("/login")
def login_page():
    return render_template("admin/login.html")


@bp.route("/login", methods=["POST"])
def login():
    check_csrf()
    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    admin = get_db().scalar(select(Admin).where(Admin.username == username))
    if admin and admin.check_password(password):
        session.clear()
        session["admin_id"] = admin.id
        session["admin_username"] = admin.username
        flash("Welcome to the admin area.", "success")
        return back_to_dashboard()
    flash("Invalid username or password.", "danger")
    return redirect(url_for("admin.login_page"), code=303)


@bp.route("/logout", methods=["POST"])
def logout():
    check_csrf()
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("catalog.index"), code=303)


@bp.route("")
def dashboard():
    products = get_db().scalars(select(Product).order_by(Product.name)).all()
    categories = get_db().scalars(select(Category).order_by(Category.name)).all()
    return render_template(
        "admin/dashboard.html",
        products=products,
        categories=categories,
    )


# ---------------------------------------------------------------- products (UC-14, FR-ADM-02, FR-ADM-09)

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
        "category_id": request.form.get("category_id", "").strip() or None,
        "stock_quantity": request.form.get("stock_quantity", "0") or "0",
        "is_active": request.form.get("is_active") == "on",
    }


def category_is_valid(category_id):
    """No category is allowed (ER-01: product.category_id is NULL-able); otherwise it must exist."""
    if category_id is None:
        return True
    return category_id.isdigit() and get_db().get(Category, int(category_id)) is not None


def confirm_page(heading, consequence, action, button_label, cancel_url, danger=False, irreversible=False):
    """The confirmation step before an administrator action (UC-14 4a1, UC-15 4b/4c, UF-02)."""
    return render_template(
        "admin/confirm_action.html",
        heading=heading,
        consequence=consequence,
        action=action,
        button_label=button_label,
        cancel_url=cancel_url,
        danger=danger,
        irreversible=irreversible,
    )


def confirm_delete_page(item_label, consequence, action, cancel_url=None):
    return confirm_page(
        f"Delete {item_label}?", consequence, action, "Yes, delete",
        cancel_url or url_for("admin.dashboard"), danger=True, irreversible=True,
    )


@bp.route("/products/new")
def product_new_page():
    return product_form_page()


@bp.route("/products/new", methods=["POST"])
def product_new():
    check_csrf()
    values = product_form_values()
    form, errors = validate_product(values)
    if not category_is_valid(values["category_id"]):
        errors.append("Choose an existing category or Uncategorized.")
    if errors:
        return product_form_page(values=values, errors=errors)
    get_db().add(Product(**form.model_dump()))
    get_db().commit()
    flash("Product created.", "success")
    return back_to_dashboard()


@bp.route("/products/<int:product_id>/edit")
def product_edit_page(product_id):
    return product_form_page(product=find_or_404(Product, product_id))


@bp.route("/products/<int:product_id>/edit", methods=["POST"])
def product_edit(product_id):
    check_csrf()
    product = find_or_404(Product, product_id)
    values = product_form_values()
    form, errors = validate_product(values)
    if not category_is_valid(values["category_id"]):
        errors.append("Choose an existing category or Uncategorized.")
    if errors:
        return product_form_page(product=product, values=values, errors=errors)
    for field, value in form.model_dump().items():
        setattr(product, field, value)
    get_db().commit()
    flash("Product updated.", "success")
    return back_to_dashboard()


@bp.route("/products/<int:product_id>/delete")
def product_delete_page(product_id):
    product = find_or_404(Product, product_id)
    return confirm_delete_page(
        f"“{product.name}”",
        "The product is removed from the catalog and from every saved cart. "
        "Past orders keep their copy of its name and price.",
        url_for("admin.product_delete", product_id=product.id),
    )


@bp.route("/products/<int:product_id>/delete", methods=["POST"])
def product_delete(product_id):
    check_csrf()
    product = find_or_404(Product, product_id)
    name = product.name
    get_db().delete(product)
    get_db().commit()
    flash(f"Deleted {name}.", "success")
    return back_to_dashboard()


# ---------------------------------------------------------------- categories (UC-14, FR-ADM-03)

@bp.route("/categories", methods=["POST"])
def category_new():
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
    return back_to_dashboard()


@bp.route("/categories/<int:category_id>/rename", methods=["POST"])
def category_rename(category_id):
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
    return back_to_dashboard()


def uncategorized_note(count):
    if count == 0:
        return "No products use this category."
    noun = "product" if count == 1 else "products"
    return f"{count} {noun} in this category will become Uncategorized."


@bp.route("/categories/<int:category_id>/delete")
def category_delete_page(category_id):
    category = find_or_404(Category, category_id)
    return confirm_delete_page(
        f"the category “{category.name}”",
        uncategorized_note(len(category.products)),
        url_for("admin.category_delete", category_id=category.id),
    )


@bp.route("/categories/<int:category_id>/delete", methods=["POST"])
def category_delete(category_id):
    # ER-01: product.category_id is ON DELETE SET NULL, so the category's
    # products stay in the catalog as Uncategorized.
    check_csrf()
    category = find_or_404(Category, category_id)
    name, count = category.name, len(category.products)
    get_db().delete(category)
    get_db().commit()
    if count:
        moved = f"{count} product{'' if count == 1 else 's'} {'is' if count == 1 else 'are'} now Uncategorized."
        flash(f"Deleted category {name}. {moved}", "success")
    else:
        flash(f"Deleted category {name}.", "success")
    return back_to_dashboard()
