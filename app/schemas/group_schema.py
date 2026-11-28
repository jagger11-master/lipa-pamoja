"""Group bill schemas."""
from pydantic import BaseModel, Field, field_validator, model_validator
from typing import Literal, Optional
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


class ParticipantInput(BaseModel):
    """Participant (customer) input for campaign creation."""

    name: str
    phone_number: str
    # Optional custom amount. Give it for every participant, or for none (equal split).
    amount_due: Optional[int] = Field(default=None, gt=0)

    @field_validator("phone_number")
    @classmethod
    def phone_valid(cls, v: str) -> str:
        return validate_phone(v)


class GroupCreate(BaseModel):
    """Create group bill / collection campaign payload."""

    title: str = Field(min_length=1, max_length=255)
    total_amount: int
    participants: list[ParticipantInput] = Field(min_length=1)
    # Send each customer an SMS (Briq) telling them about their new debt.
    notify_customers: bool = False

    @field_validator("total_amount")
    @classmethod
    def amount_positive(cls, v: int) -> int:
        if v <= 0:
            raise ValueError("Total amount must be positive")
        return v

    @field_validator("participants")
    @classmethod
    def unique_phones(cls, v: list[ParticipantInput]) -> list[ParticipantInput]:
        phones = [p.phone_number for p in v]
        if len(phones) != len(set(phones)):
            raise ValueError("Each participant must have a different phone number")
        return v

    @model_validator(mode="after")
    def custom_amounts(self):
        given = [p.amount_due for p in self.participants if p.amount_due is not None]
        if given and len(given) != len(self.participants):
            raise ValueError("Give amount_due for every participant, or for none (equal split)")
        if given and sum(given) != self.total_amount:
            raise ValueError(f"total_amount ({self.total_amount}) must equal the sum of amount_due ({sum(given)})")
        return self


class RemindRequest(BaseModel):
    """How to remind unpaid customers."""

    # push = mobile-money payment prompt only; sms = SMS reminder only;
    # both = SMS reminder and payment prompt.
    method: Literal["push", "sms", "both"] = "push"
    # Only these customers (default: everyone who has not fully paid).
    participant_ids: Optional[list[str]] = None


class ParticipantResponse(BaseModel):
    """Participant in group response."""

    id: str
    phone_number: str
    name: Optional[str] = None
    amount_due: int
    amount_paid: int
    payment_status: str
    created_at: datetime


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


class GroupListItem(BaseModel):
    id: str
    title: str
    total_amount: int
    total_collected: int
    status: str
    participants_count: int
    paid_count: int
    created_at: datetime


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
