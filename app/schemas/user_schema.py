"""User schemas."""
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


class UserCreate(BaseModel):
    """Create user payload."""

    phone_number: str
    name: Optional[str] = None

    @field_validator("phone_number")
    @classmethod
    def phone_valid(cls, v: str) -> str:
        return validate_phone(v)


class UserResponse(BaseModel):
    """User response."""

    id: str
    phone_number: str
    name: Optional[str] = None
    created_at: datetime

    class Config:
        from_attributes = True
