"""Predict which customers will pay, and forecast how much a campaign will collect.

Uses only real records in this database (no synthetic data):

* Training labels come from past participants whose outcome is known:
  paid (1), or still unpaid RESOLVE_AFTER_DAYS after their campaign started (0).
* With at least MIN_TRAINING_EXAMPLES labelled rows containing both outcomes,
  a logistic regression is trained on them.
* Otherwise (e.g. a brand-new deployment) each customer's probability is a
  Bayesian estimate from their own payment history across campaigns, with a
  Beta prior centred on the database's Laplace-smoothed pay rate (0.5 if there is none).
"""
import math
from collections import defaultdict
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models.group import GroupBill
from app.models.participant import Participant, PaymentStatus
from app.models.payment import Payment, PaymentRecordStatus

RESOLVE_AFTER_DAYS = 14
MIN_TRAINING_EXAMPLES = 20
PRIOR_STRENGTH = 2.0
FEATURE_NAMES = ["previous_campaigns", "previous_pay_rate", "failed_attempts", "log10_amount", "days_open"]


def _aware(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


def _sigmoid(z: float) -> float:
    if z < -30:
        return 0.0
    if z > 30:
        return 1.0
    return 1 / (1 + math.exp(-z))


class _LogisticRegression:
    """Small L2-regularised logistic regression (batch gradient descent, standardised features)."""

    def fit(self, X: list[list[float]], y: list[int], epochs: int = 600, lr: float = 0.3, l2: float = 0.01):
        n, d = len(X), len(X[0])
        self.mean = [sum(r[j] for r in X) / n for j in range(d)]
        self.std = [
            (math.sqrt(sum((r[j] - self.mean[j]) ** 2 for r in X) / n) or 1.0) for j in range(d)
        ]
        Xs = [self._scale(r) for r in X]
        self.w, self.b = [0.0] * d, 0.0
        for _ in range(epochs):
            gw, gb = [0.0] * d, 0.0
            for xi, yi in zip(Xs, y):
                err = _sigmoid(sum(w * x for w, x in zip(self.w, xi)) + self.b) - yi
                for j in range(d):
                    gw[j] += err * xi[j]
                gb += err
            self.w = [w - lr * (g / n + l2 * w) for w, g in zip(self.w, gw)]
            self.b -= lr * gb / n
        correct = sum((self.predict(x) >= 0.5) == bool(t) for x, t in zip(X, y))
        self.train_accuracy = correct / n
        return self

    def _scale(self, row):
        return [(v - m) / s for v, m, s in zip(row, self.mean, self.std)]

    def predict(self, row) -> float:
        xs = self._scale(row)
        return _sigmoid(sum(w * x for w, x in zip(self.w, xs)) + self.b)


class _Data:
    """Everything the model needs, loaded once."""

    def __init__(self, db: Session):
        self.now = datetime.now(timezone.utc)
        self.groups = {g.id: g for g in db.query(GroupBill).all()}
        self.participants = db.query(Participant).all()
        self.failed = defaultdict(int)
        for pay in db.query(Payment).filter(Payment.status == PaymentRecordStatus.FAILED).all():
            # Requests the provider rejected (config/validation errors) say nothing about the customer.
            if pay.provider_status != "REQUEST_REJECTED":
                self.failed[pay.participant_id] += 1
        # phone -> [(group_id, paid)] for participants whose outcome is known
        self.outcomes = defaultdict(list)
        for p in self.participants:
            label = self.label(p)
            if label is not None:
                self.outcomes[p.phone_number].append((p.group_id, label))

    def days_open(self, p: Participant) -> float:
        group = self.groups.get(p.group_id)
        created = group.created_at if group and group.created_at else self.now
        return max(0.0, (self.now - _aware(created)).total_seconds() / 86400)

    def label(self, p: Participant):
        if p.payment_status == PaymentStatus.PAID:
            return 1
        if self.days_open(p) >= RESOLVE_AFTER_DAYS:
            return 0
        return None

    def history(self, p: Participant) -> tuple[int, int]:
        """(campaigns with known outcome, of which paid) for this phone, excluding p's own campaign."""
        past = [paid for gid, paid in self.outcomes[p.phone_number] if gid != p.group_id]
        return len(past), sum(past)

    def features(self, p: Participant) -> list[float]:
        n, paid = self.history(p)
        return [
            float(n),
            (paid + 1) / (n + 2),  # Laplace-smoothed previous pay rate
            float(self.failed[p.id]),
            math.log10(max(p.amount_due, 1)),
            self.days_open(p),
        ]


def _risk(prob: float) -> str:
    return "LOW" if prob >= 0.7 else "MEDIUM" if prob >= 0.4 else "HIGH"


def _basis(n: int, paid: int, failed: int) -> str:
    parts = [f"amelipa {paid} kati ya kampeni {n} zilizopita" if n else "hana historia ya kampeni zilizopita"]
    if failed:
        parts.append(f"malipo {failed} yaliyoshindikana")
    return "; ".join(parts)


def predict_group(db: Session, group_id: str) -> dict:
    """Per-customer pay probabilities and the expected collection for one campaign."""
    data = _Data(db)
    labelled = [p for p in data.participants if data.label(p) is not None]
    y = [data.label(p) for p in labelled]

    model = None
    if len(labelled) >= MIN_TRAINING_EXAMPLES and 0 < sum(y) < len(y):
        model = _LogisticRegression().fit([data.features(p) for p in labelled], y)
    # Laplace-smoothed so a handful of records can't push the prior to 0 or 1.
    base_rate = (sum(y) + 1) / (len(y) + 2)

    members = [p for p in data.participants if p.group_id == group_id]
    members.sort(key=lambda p: _aware(p.created_at) if p.created_at else data.now)
    predictions = []
    expected = 0.0
    for p in members:
        n, paid = data.history(p)
        if p.payment_status == PaymentStatus.PAID:
            prob = 1.0
        elif model:
            prob = model.predict(data.features(p))
        else:
            prob = (paid + PRIOR_STRENGTH * base_rate) / (n + PRIOR_STRENGTH)
        outstanding = max(p.amount_due - p.amount_paid, 0)
        expected += p.amount_paid + outstanding * prob
        predictions.append({
            "participant_id": p.id,
            "name": p.name,
            "phone_number": p.phone_number,
            "amount_due": p.amount_due,
            "amount_paid": p.amount_paid,
            "pay_probability": round(prob, 2),
            "risk": _risk(prob),
            "basis": "ameshalipa" if p.payment_status == PaymentStatus.PAID
                     else _basis(n, paid, data.failed[p.id]),
        })

    total_expected = sum(p.amount_due for p in members)
    if model:
        model_info = {
            "model": "logistic_regression",
            "training_examples": len(labelled),
            "train_accuracy": round(model.train_accuracy, 2),
            "features": FEATURE_NAMES,
            "note": "Imefunzwa kwa matokeo halisi ya malipo ya biashara hii. Usahihi wa mafunzo si hakikisho la usahihi wa baadaye.",
        }
    else:
        model_info = {
            "model": "bayesian_payment_history",
            "training_examples": len(labelled),
            "train_accuracy": None,
            "features": ["previous_campaigns", "previous_pay_rate"],
            "note": (f"Bado kuna matokeo ya malipo chini ya {MIN_TRAINING_EXAMPLES} (yaliyolipwa na yasiyolipwa), "
                     "kwa hiyo uwezekano wa kila mteja unakadiriwa kutokana na historia yake ya malipo "
                     f"(kiwango cha awali {round(base_rate, 2)}). Usahihi utaongezeka kadiri malipo halisi yanavyoongezeka."),
        }
    return {
        "predictions": predictions,
        "forecast": {
            "expected_collection": round(expected),
            "expected_completion_pct": round(expected / total_expected * 100, 1) if total_expected else 0.0,
            **model_info,
        },
    }
