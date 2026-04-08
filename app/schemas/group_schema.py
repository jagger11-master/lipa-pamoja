"""Group bill schemas."""
from pydantic import BaseModel, field_validator
from typing import Optional
from datetime import datetime
from enum import Enum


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


class GroupStatus(str, Enum):
    """Group status enum."""

    OPEN = "OPEN"
    PAID = "PAID"
    PARTIAL = "PARTIAL"


class ParticipantInput(BaseModel):
    """Participant input for group creation."""

    name: str
    phone_number: str

    @field_validator("phone_number")
    @classmethod
    def phone_valid(cls, v: str) -> str:
        return validate_phone(v)


class GroupCreate(BaseModel):
    """Create group bill payload."""

    title: str
    total_amount: int
    participants: list[ParticipantInput]

    @field_validator("total_amount")
    @classmethod
    def amount_positive(cls, v: int) -> int:
        if v <= 0:
            raise ValueError("Total amount must be positive")
        return v


class ParticipantResponse(BaseModel):
    """Participant in group response."""

    id: str
    phone_number: str
    name: Optional[str] = None
    amount_due: int
    amount_paid: int
    payment_status: str
    created_at: datetime

    class Config:
        from_attributes = True


class GroupResponse(BaseModel):
    """Group bill response."""

    id: str
    title: str
    total_amount: int
    share_amount: int
    status: str
    participants_count: int
    paid_count: int
    total_collected: int
    participants: list[ParticipantResponse]
    created_at: datetime

    class Config:
        from_attributes = True


class GroupSummaryResponse(BaseModel):
    """Group creation summary."""

    id: str
    title: str
    total_amount: int
    share_amount: int
    participants_count: int
    participants: list[ParticipantResponse]
    status: str
    message: str
