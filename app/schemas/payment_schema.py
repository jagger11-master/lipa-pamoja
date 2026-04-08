"""Payment schemas."""
from pydantic import BaseModel, field_validator
from typing import Optional
from datetime import datetime


def validate_phone(phone: str) -> str:
    """Validate Tanzania phone number format."""
    clean = "".join(c for c in str(phone) if c.isdigit())
    if len(clean) < 9:
        raise ValueError("Phone number must be at least 9 digits")
    if not clean.startswith("255") and not clean.startswith("0"):
        clean = "255" + clean[-9:] if len(clean) == 9 else "255" + clean
    elif clean.startswith("0"):
        clean = "255" + clean[1:]
    if len(clean) != 12:
        raise ValueError("Invalid phone number format")
    return clean


class PaymentInitiateRequest(BaseModel):
    """Initiate payment request."""

    group_id: str
    phone_number: str

    @field_validator("phone_number")
    @classmethod
    def phone_valid(cls, v: str) -> str:
        return validate_phone(v)


class PaymentInitiateResponse(BaseModel):
    """Initiate payment response."""

    payment_url: str
    amount: int
    transaction_id: str
    provider_reference: str  # Use this in webhook for testing


class WebhookPayload(BaseModel):
    """Payment webhook payload."""

    provider_reference: str
    status: str
