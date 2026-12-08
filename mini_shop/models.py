"""SQLAlchemy models for the Mini Shop database (CD-01, ER-01, data dictionary).

Changing the schema
-------------------
The project has no migration tool (PB-049 was removed; see "Changing the
database schema" in the README). ``seed.py`` creates tables only when they do
not exist yet, so an existing local database keeps its old structure.

Any change in this file that alters a table - adding, removing or renaming a
column, or changing a type, length, nullability, default, unique/check
constraint or foreign-key rule - makes every teammate's local database out of
date. The app then fails with errors such as "no such column" or
"NOT NULL constraint failed". After such a change:

1. Tell the person running the code to delete ``instance/mini_shop.db`` and run
   ``python seed.py`` (the shared MySQL database is only reset with the team's
   agreement).
2. Say "requires reseed" and why in the commit message and pull request, so the
   rest of the team knows to do the same after pulling.
3. Update ER-01 and the data dictionary if the change is not already in them.

Adding a brand-new model (a new table) is lighter: running ``python seed.py``
creates the missing table and keeps existing data, so no delete is needed -
but the person running the code still has to run it, or the app fails with
"no such table". Say "run seed.py" in the commit message.

Adding methods or properties that do not change columns needs none of this.
"""

from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from pwdlib import PasswordHash

from .database import Base


password_hasher = PasswordHash.recommended()


def utc_now():
    return datetime.now(UTC)


class PasswordAuthMixin:
    """Shared salted-hash password handling for admins and customers (NFR-SEC-01)."""

    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)

    def set_password(self, password: str):
        self.password_hash = password_hasher.hash(password)

    def check_password(self, password: str):
        return password_hasher.verify(password, self.password_hash)


class Category(Base):
    __tablename__ = "category"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    products: Mapped[list["Product"]] = relationship(back_populates="category")


class Product(Base):
    __tablename__ = "product"
    __table_args__ = (
        CheckConstraint("price >= 0", name="ck_product_price_nonnegative"),
        CheckConstraint("stock_quantity >= 0", name="ck_product_stock_nonnegative"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False, index=True)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    price: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    image_url: Mapped[str | None] = mapped_column(String(255), default="", nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    stock_quantity: Mapped[int] = mapped_column(default=0, nullable=False)
    # ER-01: deleting a category leaves its products uncategorized (ON DELETE SET NULL).
    category_id: Mapped[int | None] = mapped_column(
        ForeignKey("category.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)
    category: Mapped[Category | None] = relationship(back_populates="products")

    @property
    def category_name(self) -> str:
        return self.category.name if self.category else "Uncategorized"

    def is_available(self) -> bool:
        """A product can be bought when it is shown in the catalog and in stock."""
        return bool(self.is_active) and self.stock_quantity > 0

    def reduce_stock(self, quantity: int):
        if quantity <= 0 or quantity > self.stock_quantity:
            raise ValueError(f"Cannot remove {quantity} units of {self.name} from stock")
        self.stock_quantity -= quantity

    def restore_stock(self, quantity: int):
        if quantity <= 0:
            raise ValueError("Restored quantity must be positive")
        self.stock_quantity += quantity


class Admin(PasswordAuthMixin, Base):
    __tablename__ = "admin"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


def normalize_email(email: str) -> str:
    """Emails are stored lower-case so uniqueness ignores capitalization."""
    return str(email).strip().lower()


class Customer(PasswordAuthMixin, Base):
    """Registered customer account (ER-01 ``customer``, CD-01, STM-02).

    STM-02 states: ACTIVE (``is_active`` true) and DISABLED (false) are stored;
    DELETED is the row being removed, so it cannot be reactivated (PB-054).
    """

    __tablename__ = "customer"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    shipping_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)
    cart: Mapped["Cart | None"] = relationship(back_populates="customer", cascade="all, delete-orphan", uselist=False)
    wishlist: Mapped["Wishlist | None"] = relationship(
        back_populates="customer", cascade="all, delete-orphan", uselist=False
    )
    orders: Mapped[list["Order"]] = relationship(back_populates="customer", passive_deletes=True)

    @classmethod
    def create_account(cls, name: str, email: str, password: str, shipping_address: str | None = None) -> "Customer":
        """A new ACTIVE account with a salted password hash (FR-ACC-01, NFR-SEC-01)."""
        customer = cls(name=name, email=normalize_email(email), shipping_address=shipping_address or None)
        customer.set_password(password)
        return customer

    def update_profile(self, name: str, email: str, shipping_address: str | None):
        """FR-ACC-05 / FR-ADM-05. The caller checks the email is not used by another account."""
        self.name = name
        self.email = normalize_email(email)
        self.shipping_address = shipping_address or None

    def disable(self):
        """STM-02 ACTIVE -> DISABLED: the account is kept but login is rejected."""
        self.is_active = False

    def enable(self):
        """STM-02 DISABLED -> ACTIVE."""
        self.is_active = True


class Cart(Base):
    """Saved cart of a registered customer (FR-CRT-05). Guests use the session cart."""

    __tablename__ = "cart"
    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(
        ForeignKey("customer.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)
    customer: Mapped[Customer] = relationship(back_populates="cart")
    items: Mapped[list["CartItem"]] = relationship(
        back_populates="cart", cascade="all, delete-orphan", order_by="CartItem.id"
    )


class CartItem(Base):
    __tablename__ = "cart_item"
    __table_args__ = (
        UniqueConstraint("cart_id", "product_id", name="uq_cart_item_cart_product"),
        CheckConstraint("quantity > 0", name="ck_cart_item_quantity_positive"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    cart_id: Mapped[int] = mapped_column(ForeignKey("cart.id", ondelete="CASCADE"), nullable=False)
    product_id: Mapped[int] = mapped_column(ForeignKey("product.id", ondelete="CASCADE"), nullable=False)
    quantity: Mapped[int] = mapped_column(nullable=False)
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    cart: Mapped[Cart] = relationship(back_populates="items")
    product: Mapped[Product] = relationship()

    @property
    def line_total(self):
        return self.product.price * self.quantity


class WishlistError(ValueError):
    """A wishlist change that breaks a rule. The message is shown to the customer."""


class Wishlist(Base):
    """A registered customer's wishlist (ER-01 ``wishlist``, CD-01, UC-12)."""

    __tablename__ = "wishlist"
    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(
        ForeignKey("customer.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    customer: Mapped[Customer] = relationship(back_populates="wishlist")
    items: Mapped[list["WishlistItem"]] = relationship(
        back_populates="wishlist", cascade="all, delete-orphan", order_by="WishlistItem.id"
    )

    def _item_for(self, product_id: int) -> "WishlistItem | None":
        # item.product_id is only filled in when the item is flushed, so an item
        # added in this request is matched through its product instead.
        for item in self.items:
            if item.product_id == product_id or (item.product is not None and item.product.id == product_id):
                return item
        return None

    def contains(self, product: "Product") -> bool:
        return self._item_for(product.id) is not None

    def add_product(self, product: "Product") -> "WishlistItem":
        """FR-WSH-01: only available products, and each product once (UC-12 step 2)."""
        if product is None or not product.is_available():
            name = product.name if product is not None else "That product"
            raise WishlistError(f"{name} is not available, so it cannot be added to your wishlist.")
        if self.contains(product):
            raise WishlistError(f"{product.name} is already on your wishlist.")
        item = WishlistItem(product=product)
        self.items.append(item)
        return item

    def remove_product(self, product_id: int) -> bool:
        """FR-WSH-02. Returns False when the product was not on the wishlist."""
        item = self._item_for(product_id)
        if item is None:
            return False
        self.items.remove(item)
        return True


class WishlistItem(Base):
    """A product saved to a wishlist (ER-01 ``wishlist_item``)."""

    __tablename__ = "wishlist_item"
    __table_args__ = (UniqueConstraint("wishlist_id", "product_id", name="uq_wishlist_item_wishlist_product"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    wishlist_id: Mapped[int] = mapped_column(ForeignKey("wishlist.id", ondelete="CASCADE"), nullable=False)
    product_id: Mapped[int] = mapped_column(ForeignKey("product.id", ondelete="CASCADE"), nullable=False)
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    wishlist: Mapped[Wishlist] = relationship(back_populates="items")
    product: Mapped["Product"] = relationship()


class OrderStatus:
    """Order statuses and the transitions allowed between them (STM-01, FR-ADM-08)."""

    PENDING = "Pending"
    PROCESSING = "Processing"
    SHIPPED = "Shipped"
    DELIVERED = "Delivered"
    CANCELLED = "Cancelled"
    ALL = (PENDING, PROCESSING, SHIPPED, DELIVERED, CANCELLED)

    # STM-01: every arrow in the diagram, and nothing else. DELIVERED and
    # CANCELLED are final states, so they have no next status.
    TRANSITIONS = {
        PENDING: (PROCESSING, CANCELLED),       # begin fulfillment / cancel order
        PROCESSING: (SHIPPED, CANCELLED),       # dispatch order / cancel before shipment
        SHIPPED: (DELIVERED,),                  # delivery confirmed
        DELIVERED: (),
        CANCELLED: (),
    }


class OrderStatusError(ValueError):
    """A status change that STM-01 does not allow. The message is shown to the administrator."""


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (
        CheckConstraint(
            "status IN ('Pending','Processing','Shipped','Delivered','Cancelled')",
            name="ck_orders_status",
        ),
        Index("ix_orders_customer_created", "customer_id", "created_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int | None] = mapped_column(
        ForeignKey("customer.id", ondelete="SET NULL"), nullable=True
    )
    customer_name: Mapped[str] = mapped_column(String(100), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    shipping_address: Mapped[str] = mapped_column(Text, nullable=False)
    total: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default=OrderStatus.PENDING, nullable=False)
    submission_token: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    status_updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    customer: Mapped[Customer | None] = relationship(back_populates="orders")
    items: Mapped[list["OrderItem"]] = relationship(back_populates="order", cascade="all, delete-orphan")

    # ---- STM-01 behavior (CD-01 Order operations)

    def allowed_next_statuses(self) -> tuple[str, ...]:
        return OrderStatus.TRANSITIONS.get(self.status, ())

    def can_transition_to(self, status: str) -> bool:
        return status in self.allowed_next_statuses()

    @property
    def is_final(self) -> bool:
        return not self.allowed_next_statuses()

    def update_status(self, status: str):
        """Move to ``status`` if STM-01 allows it (UC-17 step 3), else raise OrderStatusError (3a).

        Cancelling returns the ordered units to stock, since checkout removed
        them (CD-01 Product.restore_stock). Products deleted since the order was
        placed are skipped.
        """
        if status not in OrderStatus.ALL:
            raise OrderStatusError(f"“{status}” is not an order status.")
        if not self.can_transition_to(status):
            if self.is_final:
                raise OrderStatusError(f"Order #{self.id} is {self.status}, which is final; its status cannot change.")
            allowed = " or ".join(self.allowed_next_statuses())
            raise OrderStatusError(
                f"Order #{self.id} cannot go from {self.status} to {status}. It can only move to {allowed}."
            )
        if status == OrderStatus.CANCELLED:
            for item in self.items:
                if item.product is not None:
                    item.product.restore_stock(item.quantity)
        self.status = status
        self.status_updated_at = utc_now()


class OrderItem(Base):
    __tablename__ = "order_item"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_order_item_quantity_positive"),
        CheckConstraint("unit_price >= 0", name="ck_order_item_price_nonnegative"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), nullable=False)
    product_id: Mapped[int | None] = mapped_column(
        ForeignKey("product.id", ondelete="SET NULL"), nullable=True
    )
    product_name: Mapped[str] = mapped_column(String(150), nullable=False)
    quantity: Mapped[int] = mapped_column(nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    order: Mapped[Order] = relationship(back_populates="items")
    # The product, while it still exists (ER-01 "ordered as", ON DELETE SET NULL).
    product: Mapped["Product | None"] = relationship()

    @property
    def line_total(self):
        return self.unit_price * self.quantity
