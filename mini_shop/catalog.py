"""Catalog search, category filtering and sorting (FR-CAT-02 to FR-CAT-05, UC-02)."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import Select, func, or_, select

from .models import Product


SORT_OPTIONS = {
    "name_asc": ("Name: A to Z", (Product.name.asc(), Product.id.asc())),
    "name_desc": ("Name: Z to A", (Product.name.desc(), Product.id.asc())),
    "price_asc": ("Price: low to high", (Product.price.asc(), Product.name.asc())),
    "price_desc": ("Price: high to low", (Product.price.desc(), Product.name.asc())),
}
DEFAULT_SORT = "name_asc"
MAX_KEYWORD_LENGTH = 100


@dataclass(frozen=True)
class CatalogCriteria:
    keyword: str = ""
    category_id: int | None = None
    sort: str = DEFAULT_SORT

    @property
    def is_filtered(self) -> bool:
        return bool(self.keyword) or self.category_id is not None or self.sort != DEFAULT_SORT

    @classmethod
    def from_args(cls, args) -> "CatalogCriteria":
        keyword = " ".join(str(args.get("q", "")).split())[:MAX_KEYWORD_LENGTH]
        raw_category = str(args.get("category", "")).strip()
        category_id = int(raw_category) if raw_category.isdigit() else None
        sort = args.get("sort", DEFAULT_SORT)
        if sort not in SORT_OPTIONS:
            sort = DEFAULT_SORT
        return cls(keyword=keyword, category_id=category_id, sort=sort)


def escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def build_catalog_query(criteria: CatalogCriteria) -> Select:
    """Apply keyword, category and sort together in one query (FR-CAT-05)."""
    query = select(Product).where(Product.is_active.is_(True))
    for word in criteria.keyword.split():
        pattern = f"%{escape_like(word.lower())}%"
        query = query.where(
            or_(
                func.lower(Product.name).like(pattern, escape="\\"),
                func.lower(Product.description).like(pattern, escape="\\"),
            )
        )
    if criteria.category_id is not None:
        query = query.where(Product.category_id == criteria.category_id)
    return query.order_by(*SORT_OPTIONS[criteria.sort][1])
