from datetime import datetime
from decimal import Decimal
from typing import Annotated, Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints, field_validator, model_validator


class Product(BaseModel):
    product_id: int
    stock_code: str
    description: str | None
    current_price: Decimal
    is_active: bool


class ProductDetail(Product):
    stock_quantity: int | None = None
    regular_price: Decimal | None = None
    sale_ends_at: datetime | None = None
    catalog_metadata: dict | None = None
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
    catalog_metadata: dict | None = None
    regular_price: Decimal | None = None
    sale_ends_at: datetime | None = None
    stock_quantity: int | None = None


class Customer(BaseModel):
    customer_id: int
    original_customer_id: str | None
    first_name: str | None
    last_name: str | None
    email: str | None
    phone: str | None
    country: str | None


class CustomerDetail(Customer):
    city: str | None
    address: str | None
    has_account: bool
    customer_revision: str | None = None


class CustomerInput(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    first_name: str | None = Field(default=None, min_length=1, max_length=100)
    last_name: str | None = Field(default=None, min_length=1, max_length=100)
    email: str | None = Field(default=None, max_length=255, pattern=r'^[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+$')
    phone: str | None = Field(default=None, max_length=30, pattern=r'^[+]?[0-9][0-9 .()/-]*$')
    country: str | None = Field(default=None, min_length=1, max_length=100)
    city: str | None = Field(default=None, min_length=1, max_length=120)
    address: str | None = Field(default=None, min_length=1, max_length=500)

    @field_validator('*')
    @classmethod
    def reject_control_characters(cls, value):
        if isinstance(value, str) and any(ord(char) < 32 or ord(char) == 127 for char in value):
            raise ValueError('Control characters are not allowed.')
        return value

    @model_validator(mode='after')
    def names_together(self):
        if (self.first_name is None) != (self.last_name is None):
            raise ValueError('Provide both names or leave both blank.')
        return self


class CustomerCreate(CustomerInput):
    original_customer_id: str | None = Field(default=None, min_length=1, max_length=40)

    @model_validator(mode='after')
    def identifiable(self):
        if self.first_name is None and self.original_customer_id is None:
            raise ValueError('Provide a name or source ID.')
        return self


class CustomerEdit(CustomerInput):
    expected_revision: str = Field(pattern=r'^(0|[1-9][0-9]{0,18})$')

    @model_validator(mode='after')
    def explicit_contact_values(self):
        if not CustomerInput.model_fields.keys() <= self.model_fields_set:
            raise ValueError('Provide every contact field. Use null to clear an optional field.')
        return self


class CustomerOrderEntry(BaseModel):
    currency: str = 'GBP'
    order_id: str
    created_at: datetime
    total: Decimal
    status: str
    payment_method: str | None = None
    items: list[dict] = Field(default_factory=list)


class CustomerInvoiceEntry(BaseModel):
    invoice_id: int
    invoice_no: str
    invoice_date: datetime
    total: Decimal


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

class CustomerHistory(BaseModel):
    order_count: int
    recorded_order_value: Decimal
    order_values_by_currency: dict[str,Decimal] | None = None
    last_order_at: datetime | None
    orders: Page[CustomerOrderEntry]
    invoices: Page[CustomerInvoiceEntry]



class ErrorDetail(BaseModel):
    code: str
    message: str


class ErrorResponse(BaseModel):
    error: ErrorDetail


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    email: str = Field(min_length=3, max_length=255)
    password: SecretStr
    remember_me: bool = False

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
