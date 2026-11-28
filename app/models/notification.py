"""Notification (SMS) log."""
from sqlalchemy import Boolean, Column, DateTime, ForeignKey, String
from sqlalchemy.sql import func

from app.database import Base


class Notification(Base):
    """One SMS sent (or attempted) to a customer through Briq."""

    __tablename__ = "notifications"

    id = Column(String(36), primary_key=True, index=True)
    group_id = Column(String(36), ForeignKey("group_bills.id"), nullable=False, index=True)
    participant_id = Column(String(36), ForeignKey("participants.id"), nullable=True)
    phone_number = Column(String(20), nullable=False)
    # debt_created | reminder | prompt_sent | payment_received | payment_failed
    kind = Column(String(30), nullable=False)
    message = Column(String(320), nullable=False)
    sent = Column(Boolean, nullable=False, default=False)
    job_id = Column(String(120), nullable=True)
    error = Column(String(255), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
