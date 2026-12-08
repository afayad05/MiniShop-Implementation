"""Shopping-cart rules (FR-CRT-01 to FR-CRT-07, UC-03, UC-07, SD-03, SD-04).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Cart, CartItem, Customer, Product


SESSION_CART_KEY = "cart"


class CartError(ValueError):
    """A cart change that breaks a business rule. The message is shown to the user."""


def parse_quantity(raw) -> int:
    """Turn form input into an int, rejecting blanks, decimals and text."""
    text = str(raw if raw is not None else "").strip()
    if text.startswith(("-", "+")):
        sign, digits = text[0], text[1:]
    else:
        sign, digits = "", text
    if not digits.isdigit():
        raise CartError("Enter a whole number for the quantity.")
    return int(sign + digits)


def check_available(product: Product | None):
    if product is None or not product.is_active:
        raise CartError("That product is no longer available.")
    if product.stock_quantity <= 0:
        raise CartError(f"{product.name} is out of stock.")


def validate_new_quantity(product: Product, quantity: int) -> int:
    """Enforces rules related to setting a line to an exact quantity(FR-CRT-04, UC-03 8a-8c).
        returns the new quantity     
    """
    if quantity < 0:
        raise CartError("Quantity cannot be negative.")
    if quantity == 0:
        return 0
    check_available(product)
    if quantity > product.stock_quantity:
        raise CartError(
            f"Only {product.stock_quantity} of {product.name} available. "
            f"Choose {product.stock_quantity} or fewer."
        )
    return quantity


def validate_added_quantity(product: Product, already_in_cart: int, adding: int) -> int:
    """Rules for Add to Cart """
    check_available(product)
    if adding < 1:
        raise CartError("Choose a quantity of at least 1.")
    new_quantity = already_in_cart + adding
    if new_quantity > product.stock_quantity:
        if already_in_cart:
            raise CartError(
                f"Only {product.stock_quantity} of {product.name} available and "
                f"{already_in_cart} already in your cart."
            )
        raise CartError(
            f"Only {product.stock_quantity} of {product.name} available. "
            f"Choose {product.stock_quantity} or fewer."
        )
    return new_quantity


@dataclass
class CartLine:
    product: Product
    quantity: int

    @property
    def line_total(self) -> Decimal:
        return self.product.price * self.quantity

    @property
    def problem(self) -> str | None:
        if not self.product.is_active:
            return "No longer available. Remove it to continue."
        if self.product.stock_quantity <= 0:
            return "Out of stock. Remove it to continue."
        if self.quantity > self.product.stock_quantity:
            return f"Only {self.product.stock_quantity} left. Lower the quantity to continue."
        return None


class BaseCart:
    """Rules shared by session and persistent carts."""

    is_persistent = False

    def __init__(self, database: Session):
        self.database = database

    # Storage operations implemented by subclasses.
    def quantity_of(self, product_id: int) -> int:
        raise NotImplementedError

    def _store(self, product: Product, quantity: int):
        raise NotImplementedError

    def _delete(self, product_id: int):
        raise NotImplementedError

    def lines(self) -> list[CartLine]:
        raise NotImplementedError

    def clear(self):
        raise NotImplementedError

    # Business operations.
    def add_item(self, product: Product | None, quantity: int = 1) -> int:
        check_available(product)
        new_quantity = validate_added_quantity(product, self.quantity_of(product.id), quantity)
        self._store(product, new_quantity)
        return new_quantity

    def set_quantity(self, product: Product, quantity: int) -> int:
        if not self.quantity_of(product.id):
            raise CartError("That item is not in your cart.")
        new_quantity = validate_new_quantity(product, quantity)
        if new_quantity == 0:
            self._delete(product.id)
        else:
            self._store(product, new_quantity)
        return new_quantity

    def remove_item(self, product_id: int) -> bool:
        if not self.quantity_of(product_id):
            return False
        self._delete(product_id)
        return True

    def total(self, lines: list[CartLine] | None = None) -> Decimal:
        lines = self.lines() if lines is None else lines
        return sum((line.line_total for line in lines), Decimal("0.00"))

    def count(self) -> int:
        return sum(line.quantity for line in self.lines())


class SessionCart(BaseCart):
    """Guest cart stored in the Flask session."""

    def __init__(self, database: Session, flask_session):
        super().__init__(database)
        self.flask_session = flask_session

    def _items(self) -> dict[str, int]:
        return dict(self.flask_session.get(SESSION_CART_KEY, {}))

    def _save(self, items: dict[str, int]):
        # Reassigning marks the cookie session as modified.
        self.flask_session[SESSION_CART_KEY] = items

    def quantity_of(self, product_id: int) -> int:
        return int(self._items().get(str(product_id), 0))

    def _store(self, product: Product, quantity: int):
        items = self._items()
        items[str(product.id)] = quantity
        self._save(items)

    def _delete(self, product_id: int):
        items = self._items()
        items.pop(str(product_id), None)
        self._save(items)

    def lines(self) -> list[CartLine]:
        items = self._items()
        ids = [int(key) for key in items if key.isdigit()]
        products = (
            self.database.scalars(select(Product).where(Product.id.in_(ids)).order_by(Product.id)).all()
            if ids
            else []
        )
        found = {str(product.id) for product in products}
        if found != set(items):
            # Products deleted by an administrator disappear from the cart.
            self._save({key: value for key, value in items.items() if key in found})
        return [
            CartLine(product, int(items[str(product.id)]))
            for product in products
            if int(items[str(product.id)]) > 0
        ]

    def clear(self):
        self._save({})

    def count(self) -> int:
        return sum(int(quantity) for quantity in self._items().values())


class PersistentCart(BaseCart):
    """Registered customer's cart in the database (FR-CRT-05)."""

    is_persistent = True

    def __init__(self, database: Session, customer: Customer):
        super().__init__(database)
        self.customer = customer

    def _cart(self, create: bool = False) -> Cart | None:
        cart = self.database.scalar(select(Cart).where(Cart.customer_id == self.customer.id))
        if cart is None and create:
            cart = Cart(customer_id=self.customer.id)
            self.database.add(cart)
            self.database.flush()
        return cart

    def _item(self, product_id: int) -> CartItem | None:
        cart = self._cart()
        if cart is None:
            return None
        return self.database.scalar(
            select(CartItem).where(CartItem.cart_id == cart.id, CartItem.product_id == product_id)
        )

    def quantity_of(self, product_id: int) -> int:
        item = self._item(product_id)
        return item.quantity if item else 0

    def _store(self, product: Product, quantity: int):
        item = self._item(product.id)
        if item is None:
            cart = self._cart(create=True)
            self.database.add(CartItem(cart_id=cart.id, product_id=product.id, quantity=quantity))
        else:
            item.quantity = quantity
        self.database.flush()

    def _delete(self, product_id: int):
        item = self._item(product_id)
        if item is not None:
            self.database.delete(item)
            self.database.flush()

    def lines(self) -> list[CartLine]:
        cart = self._cart()
        if cart is None:
            return []
        items = self.database.scalars(
            select(CartItem).where(CartItem.cart_id == cart.id).order_by(CartItem.id)
        ).all()
        return [CartLine(item.product, item.quantity) for item in items]

    def clear(self):
        cart = self._cart()
        if cart is not None:
            items = self.database.scalars(select(CartItem).where(CartItem.cart_id == cart.id)).all()
            for item in items:
                self.database.delete(item)
            self.database.flush()


@dataclass
class MergeResult:
    """Outcome of moving a guest cart into a saved cart (CD-01 MergeResult)."""

    added: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    capped: list[str] = field(default_factory=list)


def merge_guest_cart(database: Session, guest_items: dict, customer: Customer) -> MergeResult:
    """Copy guest session items into the customer's persistent cart (UC-07, SD-04).

    Unavailable products are skipped; quantities above stock are capped. The
    caller commits on success and keeps the guest items if the commit fails.
    """
    cart = PersistentCart(database, customer)
    result = MergeResult()
    for key, raw_quantity in guest_items.items():
        try:
            product_id, quantity = int(key), int(raw_quantity)
        except (TypeError, ValueError):
            continue
        if quantity <= 0:
            continue
        product = database.get(Product, product_id)
        if product is None or not product.is_available():
            result.skipped.append(product.name if product else "A removed product")
            continue
        combined = cart.quantity_of(product.id) + quantity
        if combined > product.stock_quantity:
            combined = product.stock_quantity
            result.capped.append(product.name)
        else:
            result.added.append(product.name)
        cart._store(product, combined)
    return result
