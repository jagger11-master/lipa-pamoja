"""Plain-language insight about a campaign, written by Nebius (DeepSeek) from computed numbers.

The LLM only explains results from prediction_service; it never produces the
numbers. If Nebius is unavailable, a template sentence is returned instead and
labelled as such.
"""
import json
import logging
import re

import httpx

from app.config import settings

logger = logging.getLogger(__name__)

PROMPT = """You are Muha, the AI financial assistant of a small business in Tanzania using One Trust to collect payments.
Using ONLY the JSON below, write ONE or TWO short sentences (max 60 words) for the business owner:
the most important fact about this collection campaign and one concrete next action
(e.g. which customer to follow up). Use exact numbers from the data, money as "1,250,000 TZS".
Do not invent numbers. No greeting, no bullet points, no markdown symbols. Reply in {language}.

{data}"""


def _template(ctx: dict, swahili: bool) -> str:
    risky = [p for p in ctx["predictions"] if p["pay_probability"] < 0.5 and p["amount_paid"] < p["amount_due"]]
    f = ctx["forecast"]
    if swahili:
        text = (f"Umekusanya {ctx['total_collected']:,} TZS kati ya {ctx['total_expected']:,} TZS "
                f"({ctx['completion_pct']}%); makadirio ni {f['expected_collection']:,} TZS.")
        if risky:
            text += f" Wasiliana kwanza na {risky[0]['name']} ({risky[0]['amount_due'] - risky[0]['amount_paid']:,} TZS)."
        return text
    text = (f"You have collected {ctx['total_collected']:,} of {ctx['total_expected']:,} TZS "
            f"({ctx['completion_pct']}%) and are forecast to reach {f['expected_collection']:,} TZS.")
    if risky:
        text += f" Follow up first with {risky[0]['name']} ({risky[0]['amount_due'] - risky[0]['amount_paid']:,} TZS outstanding)."
    return text


def _plain(text: str) -> str:
    """The dashboard shows plain text: drop markdown bold/heading markers if the model adds them."""
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"__(.+?)__", r"\1", text)
    return re.sub(r"(?m)^#{1,6}\s*", "", text)


def chat(messages: list[dict], max_tokens: int = 2500, temperature: float = 0.3) -> tuple:
    """One Nebius chat completion. Returns (text, None) on success or (None, error)."""
    if not settings.NEBIUS_API_KEY:
        return None, "NEBIUS_API_KEY not set"
    try:
        resp = httpx.post(
            settings.NEBIUS_BASE_URL.rstrip("/") + "/chat/completions",
            headers={"Authorization": f"Bearer {settings.NEBIUS_API_KEY}"},
            json={
                "model": settings.NEBIUS_MODEL,
                "messages": messages,
                # DeepSeek V4.1 Flash reasons before answering; leave room for both.
                "max_tokens": max_tokens,
                "temperature": temperature,
            },
            timeout=90,
        )
        resp.raise_for_status()
        text = _plain((resp.json()["choices"][0]["message"].get("content") or "").strip())
        if not text:
            raise ValueError("empty response from model")
        return text, None
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        if isinstance(exc, httpx.HTTPStatusError):
            error = f"HTTP {exc.response.status_code}: {exc.response.text[:200]}"
        logger.warning("Nebius call failed: %s", error)
        return None, error


def campaign_insight(ctx: dict, lang: str = "sw") -> dict:
    """Returns {"text", "source": "ai" | "template", "model", "error"}."""
    swahili = lang == "sw"
    text, error = chat([{"role": "user", "content": PROMPT.format(
        language="Kiswahili" if swahili else "English", data=json.dumps(ctx, default=str))}])
    if text:
        return {"text": text, "source": "ai", "model": settings.NEBIUS_MODEL, "error": None}
    return {"text": _template(ctx, swahili), "source": "template", "model": None, "error": error}
