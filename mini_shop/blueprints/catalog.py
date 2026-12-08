"""Catalog & Search blueprint: browse, search, filter, sort, product details (UC-01, UC-02)."""

from flask import Blueprint, abort, render_template, request
from sqlalchemy import select

from ..catalog import SORT_OPTIONS, CatalogCriteria, build_catalog_query
from ..helpers import find_or_404, get_active_cart, get_current_customer, get_db
from ..models import Category, Product, Wishlist


bp = Blueprint("catalog", __name__)


@bp.route("/")
def index():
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


@bp.route("/products/<int:product_id>")
def product_detail(product_id):
    product = find_or_404(Product, product_id)
    if not product.is_active:
        abort(404)
    in_cart = get_active_cart().quantity_of(product.id)
    customer = get_current_customer()
    wishlist = (
        get_db().scalar(select(Wishlist).where(Wishlist.customer_id == customer.id)) if customer else None
    )
    in_wishlist = bool(wishlist and wishlist.contains(product))
    return render_template("product_detail.html", product=product, in_cart=in_cart, in_wishlist=in_wishlist)
