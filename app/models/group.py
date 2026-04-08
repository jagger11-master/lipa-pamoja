"""GroupBill model."""
from sqlalchemy import Column, String, Integer, DateTime, Enum, ForeignKey
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from app.database import Base
import enum


class GroupStatus(str, enum.Enum):
    """Group bill payment status."""

    OPEN = "OPEN"
    PAID = "PAID"
    PARTIAL = "PARTIAL"


class GroupBill(Base):
    """Group bill representing a shared expense."""

    __tablename__ = "group_bills"

    id = Column(String(36), primary_key=True, index=True)
    title = Column(String(255), nullable=False)
    total_amount = Column(Integer, nullable=False)
    share_amount = Column(Integer, nullable=False)
    created_by = Column(String(20), nullable=True)  # phone_number of creator
    status = Column(
        Enum(GroupStatus),
        default=GroupStatus.OPEN,
        nullable=False
    )
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    participants = relationship(
        "Participant",
        back_populates="group",
        cascade="all, delete-orphan"
    )
    payments = relationship(
        "Payment",
        back_populates="group",
        cascade="all, delete-orphan"
    )
