"""Account payloads never accept public role selection or plaintext password output."""
from typing import Literal
from email.headerregistry import Address
from email.errors import HeaderParseError

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator
from .schemas import LoginRequest


class EmailRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    email: str = Field(min_length=3, max_length=255)
    @field_validator('email')
    @classmethod
    def email_format(cls, value):
        LoginRequest.email_format(value)
        try:
            address = Address(addr_spec=value)
            if address.addr_spec != value or not address.username or '.' not in address.domain:
                raise ValueError('Invalid email.')
        except (ValueError, IndexError, HeaderParseError):
            raise ValueError('A single valid email address is required.') from None
        return value


class ProfileRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)

    @field_validator('first_name', 'last_name')
    @classmethod
    def name_valid(cls, value):
        if value != value.strip() or any(ord(c)<32 for c in value):
            raise ValueError('Invalid name.')
        return value


class AccountProfile(EmailRequest, ProfileRequest):
    pass


class RegisterRequest(AccountProfile):
    password: SecretStr

    @field_validator('password')
    @classmethod
    def new_password(cls, value):
        validate_password(value)
        return value


def validate_password(value):
    text = value.get_secret_value()
    if not 12 <= len(text) <= 128 or len(text.encode('utf-8')) > 512:
        raise ValueError('Password must contain 12-128 characters, at most 512 UTF-8 bytes.')


AccountRole = Literal['super_admin', 'supervisor', 'payment_admin', 'logistics_manager', 'courier', 'customer', 'expense_manager']
AssignableAccountRole = Literal['super_admin', 'supervisor', 'customer', 'expense_manager']


class StaffAccountRequest(RegisterRequest):
    role: AssignableAccountRole


class AccountRoleRequest(EmailRequest):
    role: AssignableAccountRole


class TeamAccountUpdate(AccountProfile):
    role: AccountRole
    is_active: bool = Field(strict=True)


class ChangePasswordRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    current_password: SecretStr
    new_password: SecretStr

    @field_validator('current_password')
    @classmethod
    def current_valid(cls, value):
        return LoginRequest.password_length(value)

    @field_validator('new_password')
    @classmethod
    def new_valid(cls, value):
        validate_password(value)
        return value


class ResetPasswordRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    token: SecretStr
    new_password: SecretStr

    @field_validator('token')
    @classmethod
    def token_valid(cls, value):
        import re
        if not re.fullmatch(r'[A-Za-z0-9_-]{43}', value.get_secret_value()):
            raise ValueError('Invalid reset token.')
        return value

    @field_validator('new_password')
    @classmethod
    def new_valid(cls, value):
        validate_password(value)
        return value
