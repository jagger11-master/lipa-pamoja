"""Daily business journal, profit & loss, and AI assistant routes."""
from datetime import date
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.business_entry import BusinessEntry
from app.services import journal_service
from app.utils.id_generator import generate_id

router = APIRouter(prefix="/business", tags=["Business journal & AI"])

Kind = Literal["sale", "collection", "purchase", "expense", "credit_sale"]


class NoteRequest(BaseModel):
    note: str = Field(min_length=3, max_length=4000)


class EntryIn(BaseModel):
    kind: Kind
    description: str = Field(min_length=1, max_length=255)
    quantity: Optional[float] = Field(default=None, ge=0)
    unit_price: Optional[int] = Field(default=None, ge=0)
    amount: int = Field(ge=0)


class SaveEntriesRequest(BaseModel):
    entry_date: Optional[date] = None  # default: today (Tanzania time)
    source: Literal["ai", "manual"] = "manual"
    entries: list[EntryIn] = Field(min_length=1, max_length=100)


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    history: list[ChatTurn] = Field(default_factory=list)


@router.post("/journal/parse")
def parse_note(payload: NoteRequest):
    """AI reads a free-text note (Kiswahili/English) into entries. Nothing is saved."""
    return journal_service.parse_note(payload.note)


@router.post("/entries")
def save_entries(payload: SaveEntriesRequest, db: Session = Depends(get_db)):
    """Save confirmed entries for a day."""
    day = payload.entry_date or journal_service.today_local()
    ids = []
    for e in payload.entries:
        entry = BusinessEntry(
            id=generate_id(12), entry_date=day, kind=e.kind, description=e.description.strip(),
            quantity=e.quantity, unit_price=e.unit_price, amount=e.amount, source=payload.source,
        )
        db.add(entry)
        ids.append(entry.id)
    db.commit()
    return {"saved": len(ids), "ids": ids, "date": day.isoformat(),
            "figures": journal_service.day_figures(db, day)}


@router.delete("/entries/{entry_id}")
def delete_entry(entry_id: str, db: Session = Depends(get_db)):
    entry = db.query(BusinessEntry).filter(BusinessEntry.id == entry_id).first()
    if not entry:
        raise HTTPException(status_code=404, detail="Entry not found")
    db.delete(entry)
    db.commit()
    return {"deleted": entry_id}


@router.get("/daily")
def daily(day: Optional[date] = Query(None, alias="date"), db: Session = Depends(get_db)):
    """Profit & loss for one day, the last 7 days, alerts and the day's entries."""
    return journal_service.daily_report(db, day or journal_service.today_local())


@router.get("/daily/summary")
def daily_summary(day: Optional[date] = Query(None, alias="date"),
                  lang: str = Query("sw", pattern="^(en|sw)$"), db: Session = Depends(get_db)):
    """AI explanation of the day's figures (template text if the AI is unavailable)."""
    report = journal_service.daily_report(db, day or journal_service.today_local())
    return {**journal_service.daily_summary(report, lang), "alerts": report["alerts"]}


@router.post("/ask")
def ask(payload: AskRequest, db: Session = Depends(get_db)):
    """Chat with the AI about the business (answers only from recorded data)."""
    return journal_service.ask(db, payload.question, [t.model_dump() for t in payload.history])
