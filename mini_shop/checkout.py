"""Checkout and order creation (FR-ORD-03 to FR-ORD-06, FR-CRT-07, NFR-REL-01, SD-05)."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from .cart import BaseCart
from .models import Customer, Order, OrderItem, Product
from .schemas import CheckoutForm


class CheckoutError(Exception):
    """Checkout could not be completed. ``messages`` are shown to the customer."""

    def __init__(self, *messages: str):
        super().__init__(" ".join(messages))
        self.messages = list(messages)


class StockError(CheckoutError):
    """One or more cart lines can no longer be bought (UC-04 alternative flow 6a)."""


class OrderSaveError(CheckoutError):
    """The database refused the order; nothing was saved (UC-04 alternative flow 7a)."""


def find_order_by_token(database: Session, token: str) -> Order | None:
    if not token:
        return None
    return database.scalar(select(Order).where(Order.submission_token == token))


def place_order(
    database: Session,
    cart: BaseCart,
    form: CheckoutForm,
    submission_token: str,
    customer: Customer | None = None,
) -> tuple[Order, bool]:
    """Create the order, its items and the stock changes in one transaction.

    Returns ``(order, created)``. ``created`` is False when the same submission
    token was already used, in which case the existing order is returned and
    nothing new is written (FR-ORD-06).

    A guest's session cart is cleared only after the commit succeeds, and a
    persistent cart is cleared inside the transaction, so a failed checkout always
    leaves the cart as it was (FR-CRT-07).
    """
    existing = find_order_by_token(database, submission_token)
    if existing is not None:
        return existing, False

    lines = cart.lines()
    if not lines:
        raise CheckoutError("Your cart is empty.")

    try:
        product_ids = [line.product.id for line in lines]
        locked = {
            product.id: product
            for product in database.scalars(
                select(Product)
                .where(Product.id.in_(product_ids))
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        }

        problems = []
        for line in lines:
            product = locked.get(line.product.id)
            if product is None or not product.is_available():
                problems.append(f"{line.product.name} is no longer available.")
            elif line.quantity > product.stock_quantity:
                problems.append(
                    f"Only {product.stock_quantity} of {product.name} left; "
                    f"your cart has {line.quantity}."
                )
        if problems:
            database.rollback()
            raise StockError(*problems)

        order = Order(
            customer_id=customer.id if customer else None,
            customer_name=form.name,
            email=str(form.email),
            shipping_address=form.address,
            total=cart.total(lines),
            submission_token=submission_token,
        )
        for line in lines:
            order.items.append(
                OrderItem(
                    product_id=line.product.id,
                    product_name=line.product.name,
                    quantity=line.quantity,
                    unit_price=line.product.price,
                )
            )
        database.add(order)
        database.flush()

        for line in lines:
            locked[line.product.id].reduce_stock(line.quantity)
        if cart.is_persistent:
            cart.clear()
        database.commit()
    except StockError:
        raise
    except IntegrityError:
        database.rollback()
        duplicate = find_order_by_token(database, submission_token)
        if duplicate is not None:
            return duplicate, False
        raise OrderSaveError("We could not save your order. Your cart has not changed; please try again.")
    except (SQLAlchemyError, ValueError):
        database.rollback()
        raise OrderSaveError("We could not save your order. Your cart has not changed; please try again.")

    if not cart.is_persistent:
        cart.clear()
    return order, True
