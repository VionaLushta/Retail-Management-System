from datetime import datetime
from decimal import Decimal
from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator


class Product(BaseModel):
    product_id: int
    stock_code: str
    description: str | None
    current_price: Decimal
    is_active: bool


class StockProduct(Product):
    stock_quantity: int | None = None


class Customer(BaseModel):
    customer_id: int
    original_customer_id: str | None
    first_name: str | None
    last_name: str | None
    email: str | None
    phone: str | None
    country: str | None


class Invoice(BaseModel):
    payment_status: str | None = None
    invoice_id: int
    invoice_no: str
    invoice_date: datetime
    customer: Customer | None
    total: Decimal


class InvoiceItem(BaseModel):
    invoice_item_id: int
    product: Product
    quantity: int
    unit_price: Decimal
    line_total: Decimal


class InvoiceDetail(Invoice):
    items: list[InvoiceItem]


T = TypeVar('T')


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    page_size: int


class ErrorDetail(BaseModel):
    code: str
    message: str


class ErrorResponse(BaseModel):
    error: ErrorDetail


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    email: str = Field(min_length=3, max_length=255)
    password: SecretStr

    @field_validator('email')
    @classmethod
    def email_format(cls, value):
        # Keep exact existing email identity; do not invent case-insensitive
        # uniqueness when the existing database UNIQUE is case-sensitive.
        if value != value.strip() or value.count('@') != 1 or not all(value.split('@')) or any(c.isspace() for c in value):
            raise ValueError('Invalid email.')
        return value

    @field_validator('password')
    @classmethod
    def password_length(cls, value):
        if not 1 <= len(value.get_secret_value()) <= 128 or len(value.get_secret_value().encode('utf-8')) > 512:
            raise ValueError('Invalid password length.')
        return value


class AuthUser(BaseModel):
    user_id: int
    first_name: str
    last_name: str
    email: str
    role: str
    is_active: bool
