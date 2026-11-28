from datetime import datetime
from decimal import Decimal
from typing import Annotated, Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints, field_validator


class Product(BaseModel):
    product_id: int
    stock_code: str
    description: str | None
    current_price: Decimal
    is_active: bool


class ProductDetail(Product):
    catalog_revision: str | None = None


class ProductInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    stock_code: Annotated[str, StringConstraints(strip_whitespace=True, max_length=60,
                                                 pattern=r'^[A-Za-z0-9][A-Za-z0-9._-]*$')]
    description: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    current_price: Decimal = Field(ge=0, max_digits=12, decimal_places=2, allow_inf_nan=False)

    @field_validator('description')
    @classmethod
    def valid_description(cls, value):
        if '\x00' in value:
            raise ValueError('Description contains a NUL character.')
        return value


class ProductRevision(BaseModel):
    model_config = ConfigDict(extra='forbid')
    expected_revision: Annotated[str, StringConstraints(pattern=r'^(0|[1-9][0-9]{0,18})$')]


class ProductEdit(ProductInput, ProductRevision):
    pass


class ProductStatus(ProductRevision):
    is_active: bool = Field(strict=True)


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
