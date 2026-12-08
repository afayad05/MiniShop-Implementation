"""Pydantic models keep form validation in Python."""

from decimal import Decimal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, ValidationError, ValidationInfo, field_validator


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


# ---------------------------------------------------------------- customer accounts (UC-05, UC-06, UC-09)

class RegistrationForm(BaseModel):
    """FR-ACC-01, UC-05 step 4: required fields and matching passwords."""

    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=2, max_length=100)
    email: EmailStr = Field(max_length=255)
    password: str = Field(min_length=8, max_length=128)
    confirm_password: str

    @field_validator("confirm_password")
    @classmethod
    def passwords_match(cls, value, info: ValidationInfo):
        if "password" in info.data and value != info.data["password"]:
            raise ValueError("Passwords do not match.")
        return value


REGISTRATION_FIELD_HINTS = {
    "name": "Enter your name (2 to 100 characters).",
    "email": "Enter a valid email address, such as name@example.com.",
    "password": "Use at least 8 characters.",
    "confirm_password": "Re-enter the same password.",
}


class LoginForm(BaseModel):
    """FR-ACC-02, UC-06 step 4."""

    model_config = ConfigDict(str_strip_whitespace=True)

    email: EmailStr
    password: str = Field(min_length=1)


LOGIN_FIELD_HINTS = {
    "email": "Enter the email address you registered with.",
    "password": "Enter your password.",
}


class ProfileForm(BaseModel):
    """FR-ACC-05, UC-09 step 6 (also used by administrators, FR-ADM-05)."""

    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=2, max_length=100)
    email: EmailStr = Field(max_length=255)
    shipping_address: str = Field(default="", max_length=500)

    @field_validator("shipping_address")
    @classmethod
    def address_blank_or_complete(cls, value):
        if value and len(value) < 10:
            raise ValueError("Address too short")
        return value


PROFILE_FIELD_HINTS = {
    "name": "Enter your name (2 to 100 characters).",
    "email": "Enter a valid email address, such as name@example.com.",
    "shipping_address": "Leave blank, or enter a full shipping address (10 to 500 characters).",
}


# ---------------------------------------------------------------- administrator customer management (UC-15)

class AdminCustomerCreateForm(ProfileForm):
    """FR-ADM-05, UC-15 4a: customer details and a password."""

    password: str = Field(min_length=8, max_length=128)


class AdminCustomerEditForm(ProfileForm):
    """FR-ADM-05, UC-15 steps 6-7. A blank new password keeps the current one."""

    new_password: str = Field(default="", max_length=128)

    @field_validator("new_password")
    @classmethod
    def blank_or_long_enough(cls, value):
        if value and len(value) < 8:
            raise ValueError("Password too short")
        return value


ADMIN_CUSTOMER_FIELD_HINTS = {
    **PROFILE_FIELD_HINTS,
    "name": "Enter the customer's name (2 to 100 characters).",
    "password": "Use at least 8 characters.",
    "new_password": "Leave blank to keep the current password, or use at least 8 characters.",
}
