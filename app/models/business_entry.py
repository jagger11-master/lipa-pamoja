"""Daily business journal entries (what the owner bought, sold, spent and collected)."""
from sqlalchemy import Column, Date, DateTime, Float, Integer, String
from sqlalchemy.sql import func

from app.database import Base

# sale        goods/services sold for money received now        (cash in)
# collection  money received for earlier debts / goods on credit (cash in)
# purchase    stock bought for resale                           (cash out)
# expense     other business costs: rent, transport, salaries   (cash out)
# credit_sale goods given to a customer on credit, unpaid        (no cash yet)
ENTRY_KINDS = ("sale", "collection", "purchase", "expense", "credit_sale")


class BusinessEntry(Base):
    __tablename__ = "business_entries"

    id = Column(String(36), primary_key=True, index=True)
    entry_date = Column(Date, nullable=False, index=True)
    kind = Column(String(20), nullable=False)
    description = Column(String(255), nullable=False)
    quantity = Column(Float, nullable=True)
    unit_price = Column(Integer, nullable=True)
    amount = Column(Integer, nullable=False)
    source = Column(String(10), nullable=False, default="manual")  # ai | manual
    created_at = Column(DateTime(timezone=True), server_default=func.now())
