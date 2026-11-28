"""Daily business journal: AI reads the owner's notes, the app computes profit and loss.

The language model only (1) turns free text into structured entries, which the owner
confirms before saving, and (2) explains numbers this module computed. All totals,
profit/loss and alerts are calculated here in plain Python.
"""
import json
import re
from datetime import date, datetime, timedelta, timezone
from statistics import mean
from typing import Optional

from sqlalchemy.orm import Session

from app.models.business_entry import ENTRY_KINDS, BusinessEntry
from app.models.group import GroupBill
from app.models.participant import Participant, PaymentStatus
from app.models.payment import Payment, PaymentRecordStatus
from app.services import ai_service

try:
    from zoneinfo import ZoneInfo
    LOCAL_TZ = ZoneInfo("Africa/Dar_es_Salaam")
except Exception:  # tzdata missing
    LOCAL_TZ = timezone(timedelta(hours=3))

CASH_IN = ("sale", "collection")
CASH_OUT = ("purchase", "expense")

PARSE_PROMPT = """You turn a small Tanzanian business owner's daily note (Kiswahili or English) into bookkeeping entries.
Return ONLY JSON, no other text:
{{"entries": [{{"kind": "sale|collection|purchase|expense|credit_sale", "description": "short text", "quantity": number or null, "unit_price": integer or null, "amount": integer or null}}]}}

Kinds:
- sale: goods/services sold and paid for now (cash in)
- collection: money received for an earlier debt or goods given on credit (cash in)
- purchase: stock/goods bought for the business or for resale (cash out)
- expense: other business costs, e.g. rent, transport/nauli, salary, electricity/umeme, airtime (cash out)
- credit_sale: goods given to a customer on credit/mkopo, not paid yet

Rules:
- Money is TZS. Write amounts as integers: "elfu 5" = 5000, "elfu tatu" = 3000, "laki 2" = 200000, "milioni 1" = 1000000, "5k" = 5000.
- Use ONLY numbers stated in the note. Never guess.
- If quantity and unit_price are stated but not the total, set amount to null; the app multiplies them.
- If the money amount cannot be found, set amount to null.
- Put the customer's or supplier's name in the description when given.
- One entry per transaction. Ignore text that is not a transaction.

Note:
{note}"""

SUMMARY_PROMPT = """You are Muha, the AI financial assistant of a small business in Tanzania (One Trust app).
Using ONLY the JSON below, write 2-3 short sentences for the owner about {day}: whether the day made a
profit or loss and why, how it compares with recent days, and one concrete action for tomorrow.
Mention any alerts. Use exact numbers, money as "1,250,000 TZS". Do not invent or project numbers.
Plain text only, no markdown symbols.
No greeting, no bullet points. Reply in {language}.

{data}"""

CHAT_SYSTEM = """You are Muha, One Trust's AI business assistant for a small business owner in Tanzania.
If asked your name, say you are Muha.
Answer ONLY from the business data JSON provided. If the data cannot answer, say so and suggest what to record.
Reply in Kiswahili unless the question is in English. Be short and practical: at most 5 sentences.
Money as "1,250,000 TZS". Never invent numbers: only use numbers in the data or simple sums of
them, and never project or multiply to estimate. Profit here means cash profit: money in minus money out.
Write plain text only: no markdown, no ** or # symbols. Short numbered lines are fine."""


def today_local() -> date:
    return datetime.now(LOCAL_TZ).date()


def _local_date(dt: Optional[datetime]) -> Optional[date]:
    if not dt:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(LOCAL_TZ).date()


# ---------- AI note parsing ----------

def _extract_json(text: str) -> dict:
    match = re.search(r"\{.*\}", text, re.S)
    if not match:
        raise ValueError("no JSON in model output")
    return json.loads(match.group(0))


def clean_entries(raw: list) -> list[dict]:
    """Validate model output: known kinds, integer TZS, amount = quantity x unit_price when missing."""
    out = []
    for e in raw if isinstance(raw, list) else []:
        if not isinstance(e, dict) or e.get("kind") not in ENTRY_KINDS:
            continue
        desc = str(e.get("description") or "").strip()[:255] or e["kind"]

        def num(v):
            try:
                return float(v) if v not in (None, "") else None
            except (TypeError, ValueError):
                return None

        qty, price, amount = num(e.get("quantity")), num(e.get("unit_price")), num(e.get("amount"))
        if amount is None and qty is not None and price is not None:
            amount = qty * price
        out.append({
            "kind": e["kind"],
            "description": desc,
            "quantity": qty,
            "unit_price": int(round(price)) if price is not None else None,
            "amount": int(round(amount)) if amount is not None and amount >= 0 else None,
            "needs_amount": amount is None or amount < 0,
        })
    return out


def parse_note(note: str) -> dict:
    """Ask the AI to read a note. Nothing is saved; the owner confirms first."""
    text, error = ai_service.chat([{"role": "user", "content": PARSE_PROMPT.format(note=note)}],
                                  max_tokens=3000, temperature=0.0)
    if not text:
        return {"entries": [], "source": "unavailable", "error": error}
    try:
        entries = clean_entries(_extract_json(text).get("entries"))
    except (ValueError, json.JSONDecodeError) as exc:
        return {"entries": [], "source": "unavailable", "error": f"Could not read AI output: {exc}"}
    return {"entries": entries, "source": "ai", "error": None}


# ---------- figures ----------

def _app_collections(db: Session, start: date, end: date) -> dict:
    """Successful in-app mobile-money payments per local date, start..end inclusive."""
    totals = {}
    for p in db.query(Payment).filter(Payment.status == PaymentRecordStatus.SUCCESS).all():
        d = _local_date(p.updated_at or p.created_at)
        if d and start <= d <= end:
            totals[d] = totals.get(d, 0) + p.amount
    return totals


def day_figures(db: Session, day: date, entries: Optional[list] = None, app_in: Optional[int] = None) -> dict:
    if entries is None:
        entries = db.query(BusinessEntry).filter(BusinessEntry.entry_date == day).all()
    if app_in is None:
        app_in = _app_collections(db, day, day).get(day, 0)
    by = {k: sum(e.amount for e in entries if e.kind == k) for k in ENTRY_KINDS}
    cash_in = by["sale"] + by["collection"] + app_in
    cash_out = by["purchase"] + by["expense"]
    return {
        "date": day.isoformat(),
        "sales": by["sale"],
        "collections": by["collection"],
        "app_collections": app_in,
        "purchases": by["purchase"],
        "expenses": by["expense"],
        "credit_given": by["credit_sale"],
        "cash_in": cash_in,
        "cash_out": cash_out,
        "net": cash_in - cash_out,
        "entries_count": len(entries),
    }


def series(db: Session, end: date, days: int = 7) -> list[dict]:
    start = end - timedelta(days=days - 1)
    rows = db.query(BusinessEntry).filter(BusinessEntry.entry_date >= start,
                                          BusinessEntry.entry_date <= end).all()
    app = _app_collections(db, start, end)
    out = []
    for i in range(days):
        d = start + timedelta(days=i)
        out.append(day_figures(db, d, [e for e in rows if e.entry_date == d], app.get(d, 0)))
    return out


def alerts(today: dict, previous: list[dict]) -> list[str]:
    """Rule-based warnings comparing a day with earlier recorded days."""
    out = []
    if today["entries_count"] == 0 and today["app_collections"] == 0:
        return ["Hakuna kilichorekodiwa siku hii bado."]
    if today["net"] < 0:
        out.append(f"Siku ya hasara: matumizi yamezidi mapato kwa {-today['net']:,} TZS.")
    recorded = [d for d in previous if d["entries_count"] or d["app_collections"]]
    if recorded:
        avg_exp = mean(d["expenses"] for d in recorded)
        avg_sales = mean(d["sales"] for d in recorded)
        if avg_exp and today["expenses"] > 1.5 * avg_exp:
            out.append(f"Gharama ({today['expenses']:,} TZS) ziko juu sana kuliko wastani wa siku za karibuni ({round(avg_exp):,} TZS).")
        if avg_sales and today["sales"] < 0.5 * avg_sales:
            out.append(f"Mauzo ({today['sales']:,} TZS) ni chini ya nusu ya wastani wa siku za karibuni ({round(avg_sales):,} TZS).")
    if today["credit_given"] and today["credit_given"] > today["sales"]:
        out.append(f"Bidhaa zilizotolewa kwa mkopo ({today['credit_given']:,} TZS) ni zaidi ya mauzo ya pesa taslimu ({today['sales']:,} TZS).")
    return out


def daily_report(db: Session, day: date) -> dict:
    s = series(db, day, 8)
    today, previous = s[-1], s[:-1]
    entries = (db.query(BusinessEntry).filter(BusinessEntry.entry_date == day)
               .order_by(BusinessEntry.created_at).all())
    week = s[1:]
    return {
        "date": day.isoformat(),
        "figures": today,
        "alerts": alerts(today, previous),
        "last_7_days": week,
        "week_totals": {
            "cash_in": sum(d["cash_in"] for d in week),
            "cash_out": sum(d["cash_out"] for d in week),
            "net": sum(d["net"] for d in week),
            "credit_given": sum(d["credit_given"] for d in week),
        },
        "entries": [{
            "id": e.id, "kind": e.kind, "description": e.description, "quantity": e.quantity,
            "unit_price": e.unit_price, "amount": e.amount, "source": e.source,
        } for e in entries],
    }


# ---------- AI explanations ----------

def _summary_template(report: dict, swahili: bool) -> str:
    f = report["figures"]
    if swahili:
        word = "faida" if f["net"] >= 0 else "hasara"
        text = (f"Siku hii: mapato {f['cash_in']:,} TZS, matumizi {f['cash_out']:,} TZS, "
                f"{word} {abs(f['net']):,} TZS.")
    else:
        word = "profit" if f["net"] >= 0 else "loss"
        text = (f"This day: money in {f['cash_in']:,} TZS, money out {f['cash_out']:,} TZS, "
                f"{word} of {abs(f['net']):,} TZS.")
    if report["alerts"]:
        text += " " + report["alerts"][0]
    return text


def daily_summary(report: dict, lang: str = "sw") -> dict:
    swahili = lang == "sw"
    if report["figures"]["entries_count"] == 0 and report["figures"]["app_collections"] == 0:
        msg = "Hakuna kilichorekodiwa siku hii bado." if swahili else "Nothing recorded for this day yet."
        return {"text": msg, "source": "template", "error": None}
    data = {k: report[k] for k in ("figures", "alerts", "last_7_days", "week_totals", "entries")}
    text, error = ai_service.chat([{"role": "user", "content": SUMMARY_PROMPT.format(
        day=report["date"], language="Kiswahili" if swahili else "English",
        data=json.dumps(data, default=str))}])
    if text:
        return {"text": text, "source": "ai", "error": None}
    return {"text": _summary_template(report, swahili), "source": "template", "error": error}


def business_context(db: Session) -> dict:
    """Compact snapshot of the business for the chat assistant."""
    end = today_local()
    month = series(db, end, 30)
    campaigns = []
    for g in db.query(GroupBill).order_by(GroupBill.created_at.desc()).limit(15).all():
        parts = g.participants
        expected = sum(p.amount_due for p in parts)
        collected = sum(p.amount_paid for p in parts)
        campaigns.append({
            "title": g.title, "status": g.status.value, "expected": expected,
            "collected": collected, "outstanding": expected - collected,
            "unpaid_customers": [{"name": p.name, "owes": p.amount_due - p.amount_paid}
                                 for p in parts if p.payment_status == PaymentStatus.PENDING],
        })
    recent = (db.query(BusinessEntry).filter(BusinessEntry.entry_date >= end - timedelta(days=13))
              .order_by(BusinessEntry.entry_date.desc()).limit(80).all())
    return {
        "today": end.isoformat(),
        "daily_figures_last_30_days": [d for d in month if d["entries_count"] or d["app_collections"]],
        "totals_last_7_days": {k: sum(d[k] for d in month[-7:]) for k in ("cash_in", "cash_out", "net", "sales", "expenses", "purchases", "credit_given")},
        "totals_last_30_days": {k: sum(d[k] for d in month) for k in ("cash_in", "cash_out", "net", "sales", "expenses", "purchases", "credit_given")},
        "recent_entries": [{"date": e.entry_date.isoformat(), "kind": e.kind, "description": e.description,
                            "amount": e.amount} for e in recent],
        "collection_campaigns": campaigns,
        "total_owed_by_customers": sum(c["outstanding"] for c in campaigns),
    }


def ask(db: Session, question: str, history: Optional[list] = None) -> dict:
    ctx = business_context(db)
    messages = [{"role": "system", "content": CHAT_SYSTEM + "\n\nBusiness data JSON:\n" + json.dumps(ctx, default=str)}]
    for turn in (history or [])[-6:]:
        if turn.get("role") in ("user", "assistant") and turn.get("content"):
            messages.append({"role": turn["role"], "content": str(turn["content"])[:1000]})
    messages.append({"role": "user", "content": question})
    text, error = ai_service.chat(messages, max_tokens=3000)
    if text:
        return {"answer": text, "source": "ai", "error": None}
    t = ctx["totals_last_7_days"]
    fallback = (f"Muha hapatikani kwa sasa. Siku 7 zilizopita: mapato {t['cash_in']:,} TZS, "
                f"matumizi {t['cash_out']:,} TZS, faida/hasara {t['net']:,} TZS. "
                f"Wateja wanadaiwa jumla ya {ctx['total_owed_by_customers']:,} TZS.")
    return {"answer": fallback, "source": "template", "error": error}
