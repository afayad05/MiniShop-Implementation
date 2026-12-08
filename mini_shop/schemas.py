"""Pydantic models keep form validation in Python."""

from decimal import Decimal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, ValidationError


class CheckoutForm(BaseModel):
    """Server-side checkout validation (FR-ORD-01, FR-ORD-02)."""

    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=2, max_length=100)
    email: EmailStr = Field(max_length=255)
    address: str = Field(min_length=10, max_length=500)


CHECKOUT_FIELD_LABELS = {"name": "Name", "email": "Email", "address": "Shipping address"}

CHECKOUT_FIELD_HINTS = {
    "name": "Enter your name (2 to 100 characters).",
    "email": "Enter a valid email address, such as name@example.com.",
    "address": "Enter a full shipping address (10 to 500 characters).",
}


def field_errors(error: ValidationError, hints: dict[str, str]) -> dict[str, str]:
    """Use readable message over a Pydantic error 
    """
    messages = {}
    for item in error.errors():
        field = str(item["loc"][0]) if item["loc"] else "form"
        messages.setdefault(field, hints.get(field, item["msg"]))
    return messages


class ProductForm(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    description: str = Field(default="", max_length=2000)
    price: Decimal = Field(ge=0, decimal_places=2)
    image_url: str = Field(default="", max_length=255)
    category_id: int | None = Field(default=None, gt=0)
    stock_quantity: int = Field(default=0, ge=0, le=1_000_000)
    is_active: bool = True
