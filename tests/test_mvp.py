"""End-to-end tests for the One Trust MVP.

External providers (Tembo, Briq, Nebius) are replaced by in-test fakes so every
path can be exercised deterministically. The application itself has no mock code.
"""
import os
import tempfile
from datetime import datetime, timedelta, timezone

_db = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
os.environ["DATABASE_URL"] = f"sqlite:///{_db.name}"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.config import settings  # noqa: E402
from app.database import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models.group import GroupBill  # noqa: E402
from app.services import notification_service, payment_service, prediction_service  # noqa: E402


def receipts(sms):
    return [(ph, m) for ph, m in sms if "Tumepokea" in m]


def of_kind(sms, text):
    return [ph for ph, m in sms if text in m]
import app.routes.group_routes as group_routes  # noqa: E402

client = TestClient(app)


class FakeTembo:
    """Minimal stand-in for the Tembo v2 collection API."""

    def __init__(self):
        self.collections = {}
        self.fail_create = None

    def create_collection(self, **kw):
        if self.fail_create:
            raise self.fail_create
        cid = f"col{len(self.collections) + 1}"
        self.collections[cid] = {
            "id": cid, "idempotencyKey": kw["idempotency_key"], "reference": kw["reference"],
            "channel": kw["channel"], "msisdn": kw["msisdn"], "amount": kw["amount"],
            "status": "PENDING_ACK", "statusCode": "AWAITING_USER",
        }
        self.last_request = kw
        return dict(self.collections[cid])

    def get_collection(self, cid):
        if cid not in self.collections:
            raise payment_service.TemboError(404, "NOT_FOUND")
        return dict(self.collections[cid])

    def get_collection_by_key(self, key):
        for c in self.collections.values():
            if c["idempotencyKey"] == key:
                return dict(c)
        raise payment_service.TemboError(404, "NOT_FOUND")

    def settle(self, cid, status, code):
        self.collections[cid].update(status=status, statusCode=code)


@pytest.fixture(autouse=True)
def fresh_db(monkeypatch):
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    fake = FakeTembo()
    monkeypatch.setattr(payment_service, "create_collection", fake.create_collection)
    monkeypatch.setattr(payment_service, "get_collection", fake.get_collection)
    monkeypatch.setattr(payment_service, "get_collection_by_key", fake.get_collection_by_key)
    monkeypatch.setattr(settings, "NEBIUS_API_KEY", "")  # insight uses the template in tests
    monkeypatch.setattr(settings, "PAYMENT_PROVIDER", "tembo")  # Snippe has its own tests below
    fake.sms = []  # tests never send real SMS

    def fake_sms(phone, message):
        fake.sms.append((phone, message))
        return {"sent": True, "job_id": "test-job", "error": None}

    monkeypatch.setattr(notification_service, "send_sms", fake_sms)
    yield fake


def make_campaign(amounts=(5000, 3000, 2000), phones=None, title="School fees"):
    phones = phones or ["255754000001", "255684000002", "255654000003"][: len(amounts)]
    r = client.post("/groups/create", json={
        "title": title, "total_amount": sum(amounts),
        "participants": [{"name": f"C{i}", "phone_number": ph, "amount_due": a}
                         for i, (ph, a) in enumerate(zip(phones, amounts))],
    })
    assert r.status_code == 200, r.text
    return r.json()


# ---------- campaigns ----------

def test_custom_amounts_and_list():
    g = make_campaign()
    assert [p["amount_due"] for p in g["participants"]] == [5000, 3000, 2000]
    listed = client.get("/groups").json()
    assert listed[0]["id"] == g["id"] and listed[0]["participants_count"] == 3


def test_equal_split_still_works():
    r = client.post("/groups/create", json={"title": "Rent", "total_amount": 400000, "participants": [
        {"name": "A", "phone_number": "0754000001"}, {"name": "B", "phone_number": "0754000002"},
        {"name": "C", "phone_number": "0754000003"}]})
    assert r.status_code == 200
    assert sum(p["amount_due"] for p in r.json()["participants"]) == 400000


@pytest.mark.parametrize("body", [
    {"title": "x", "total_amount": 100, "participants": []},
    {"title": "x", "total_amount": 2000, "participants": [
        {"name": "a", "phone_number": "255754000001"}, {"name": "b", "phone_number": "0754000001"}]},
    {"title": "x", "total_amount": 9999, "participants": [
        {"name": "a", "phone_number": "255754000001", "amount_due": 5000}]},
    {"title": "x", "total_amount": 5000, "participants": [
        {"name": "a", "phone_number": "255754000001", "amount_due": 5000},
        {"name": "b", "phone_number": "255754000002"}]},
])
def test_invalid_campaigns_rejected(body):
    assert client.post("/groups/create", json=body).status_code == 422


# ---------- payments ----------

def test_payment_flow_success_and_no_double_charge(fresh_db):
    g = make_campaign()
    r = client.post("/payments/initiate", json={"group_id": g["id"], "phone_number": "255754000001"})
    assert r.status_code == 200, r.text
    pay = r.json()
    assert pay["status"] == "INITIATED"
    assert pay["channel"] == "TZ-VODACOM-C2B"  # detected from 25575...
    assert fresh_db.last_request["amount"] == 5000 and fresh_db.last_request["reference"] == pay["transaction_id"]

    # A second request while the first is pending is refused (no double charge).
    r2 = client.post("/payments/initiate", json={"group_id": g["id"], "phone_number": "255754000001"})
    assert r2.status_code == 409

    assert receipts(fresh_db.sms) == []  # no confirmation while pending
    assert fresh_db.sms == []  # starting a payment notifies once: the PIN prompt only, no SMS
    fresh_db.settle(pay["provider_reference"], "PAYMENT_ACCEPTED", "SUCCESS")
    s = client.get(f"/payments/{pay['transaction_id']}/status").json()
    assert s["status"] == "SUCCESS"
    # Exactly one confirmation SMS to the customer.
    assert len(receipts(fresh_db.sms)) == 1
    phone, msg = receipts(fresh_db.sms)[0]
    assert phone == "255754000001" and "Tumepokea 5,000 TZS" in msg and len(msg) <= 160

    grp = client.get(f"/groups/{g['id']}").json()
    assert grp["paid_count"] == 1 and grp["total_collected"] == 5000 and grp["status"] == "PARTIAL"

    # Paying again after success is refused.
    assert client.post("/payments/initiate", json={"group_id": g["id"], "phone_number": "255754000001"}).status_code == 400

    # A repeated callback neither counts the money twice nor re-sends the confirmation.
    client.post("/webhooks/payment", json={"id": pay["provider_reference"], "status": "PAYMENT_ACCEPTED"})
    assert client.get(f"/groups/{g['id']}").json()["total_collected"] == 5000
    assert len(receipts(fresh_db.sms)) == 1


def test_webhook_verifies_with_tembo_instead_of_trusting_payload(fresh_db):
    g = make_campaign()
    pay = client.post("/payments/initiate", json={"group_id": g["id"], "phone_number": "255684000002"}).json()
    assert pay["channel"] == "TZ-AIRTEL-C2B"
    fresh_db.settle(pay["provider_reference"], "PAYMENT_FAILED", "INSUFFICIENT_BALANCE")
    # Forged callback claims success; Tembo says failed -> recorded as failed.
    r = client.post("/webhooks/payment", json={"id": pay["provider_reference"], "status": "PAYMENT_ACCEPTED"})
    assert r.json()["status"] == "FAILED"
    assert client.get(f"/groups/{g['id']}").json()["total_collected"] == 0
    assert receipts(fresh_db.sms) == []  # no confirmation for a failed payment
    assert of_kind(fresh_db.sms, "hayakukamilika") == ["255684000002"]  # failure SMS instead
    # After a failure a new attempt is allowed.
    assert client.post("/payments/initiate", json={"group_id": g["id"], "phone_number": "255684000002"}).status_code == 200


def test_unknown_callback_ignored():
    r = client.post("/webhooks/payment", json={"id": "nope", "status": "PAYMENT_ACCEPTED"})
    assert r.status_code == 200 and "ignored" in r.json()["message"]


def test_tembo_rejection_is_reported_not_faked(fresh_db):
    g = make_campaign()
    fresh_db.fail_create = payment_service.TemboError(401, "INVALID_CREDENTIALS")
    r = client.post("/payments/initiate", json={"group_id": g["id"], "phone_number": "255754000001"})
    assert r.status_code == 502
    assert r.json()["detail"]["provider_reason"] == "INVALID_CREDENTIALS"
    s = client.get(f"/payments/{r.json()['detail']['transaction_id']}/status").json()
    assert s["status"] == "FAILED"
    fresh_db.fail_create = None  # failed attempt does not block a retry
    assert client.post("/payments/initiate", json={"group_id": g["id"], "phone_number": "255754000001"}).status_code == 200


def test_amount_below_tembo_minimum():
    r = client.post("/groups/create", json={"title": "tiny", "total_amount": 1000, "participants": [
        {"name": "a", "phone_number": "255754000001"}, {"name": "b", "phone_number": "255754000002"}]})
    g = r.json()
    r = client.post("/payments/initiate", json={"group_id": g["id"], "phone_number": "255754000001"})
    assert r.status_code == 400 and "1,000" in r.json()["detail"]


def test_unknown_network_needs_channel():
    g = make_campaign(amounts=(2000,), phones=["255734000009"])  # 073 = TTCL, not supported by Tembo
    r = client.post("/payments/initiate", json={"group_id": g["id"], "phone_number": "255734000009"})
    assert r.status_code == 400
    r = client.post("/payments/initiate", json={"group_id": g["id"], "phone_number": "255734000009",
                                                "channel": "TZ-TIGO-C2B"})
    assert r.status_code == 200


# ---------- dashboard & prediction ----------

def _age_group(group_id, days):
    db = SessionLocal()
    g = db.get(GroupBill, group_id)
    g.created_at = datetime.now(timezone.utc) - timedelta(days=days)
    db.commit()
    db.close()


def _pay(fake, group_id, phone):
    pay = client.post("/payments/initiate", json={"group_id": group_id, "phone_number": phone}).json()
    fake.settle(pay["provider_reference"], "PAYMENT_ACCEPTED", "SUCCESS")
    client.get(f"/payments/{pay['transaction_id']}/status")


def test_dashboard_fields_and_history_based_prediction(fresh_db):
    # Past campaign, 30 days old: customer 1 paid, customer 2 never paid.
    old = make_campaign(amounts=(4000, 4000), phones=["255754000001", "255684000002"], title="Old")
    _pay(fresh_db, old["id"], "255754000001")
    _age_group(old["id"], 30)

    new = make_campaign(amounts=(5000, 3000, 2000))
    _pay(fresh_db, new["id"], "255654000003")
    d = client.get(f"/groups/{new['id']}/dashboard").json()

    assert d["total_expected"] == 10000 and d["total_collected"] == 2000 and d["outstanding"] == 8000
    assert d["customers_paid"] == 1 and d["customers_total"] == 3 and d["completion_pct"] == 20.0
    assert d["forecast"]["model"] == "bayesian_payment_history"
    assert 2000 < d["forecast"]["expected_collection"] < 10000
    probs = {p["phone_number"]: p["pay_probability"] for p in d["predictions"]}
    assert probs["255654000003"] == 1.0
    assert probs["255754000001"] > probs["255684000002"]  # good payer ranks above non-payer
    assert d["insight"]["source"] == "template" and d["insight"]["text"]


def test_logistic_regression_used_with_enough_real_history(fresh_db):
    good = [f"2557540001{i:02d}" for i in range(12)]
    bad = [f"2556840002{i:02d}" for i in range(12)]
    for round_ in range(2):
        g = make_campaign(amounts=(2000,) * 24, phones=good + bad, title=f"Past {round_}")
        for ph in good:
            _pay(fresh_db, g["id"], ph)
        _age_group(g["id"], 40 - round_)
    new = make_campaign(amounts=(2000, 2000), phones=[good[0], bad[0]], title="Now")
    d = client.get(f"/groups/{new['id']}/dashboard?include_insight=false").json()
    assert d["forecast"]["model"] == "logistic_regression"
    assert d["forecast"]["training_examples"] >= prediction_service.MIN_TRAINING_EXAMPLES
    probs = {p["phone_number"]: p["pay_probability"] for p in d["predictions"]}
    assert probs[good[0]] > 0.7 > 0.3 > probs[bad[0]]
    assert "insight" not in d


# ---------- reminders ----------

def test_reminders_are_ussd_pushes(fresh_db):
    g = make_campaign()
    _pay(fresh_db, g["id"], "255654000003")  # one customer already paid
    r = client.post(f"/groups/{g['id']}/remind").json()
    assert r["pushed"] == 2 and r["skipped_or_failed"] == 0
    pushed = {x["phone_number"]: x for x in r["results"]}
    assert set(pushed) == {"255754000001", "255684000002"}
    assert pushed["255684000002"]["channel"] == "TZ-AIRTEL-C2B"
    # Reminding again while those prompts are pending does not send duplicates.
    r2 = client.post(f"/groups/{g['id']}/remind").json()
    assert r2["pushed"] == 0 and all(x["already_in_progress"] for x in r2["results"])
    # Only the earlier paid customer got an SMS (their confirmation); reminders send none.
    assert [ph for ph, _ in receipts(fresh_db.sms)] == ["255654000003"]
    assert of_kind(fresh_db.sms, "tumekutumia ombi") == []  # prompts are not doubled by an SMS


def test_079_numbers_detected_as_mpesa():
    assert payment_service.detect_channel("255797522868") == "TZ-VODACOM-C2B"


def test_existing_endpoints_still_work():
    g = make_campaign()
    assert client.get(f"/payments/{g['id']}/qr").headers["content-type"] == "image/png"
    assert client.get("/groups/missing").status_code == 404
    assert client.get("/health").json()["status"] == "healthy"
    assert client.get("/", follow_redirects=False).headers["location"] == "/app/"
    assert client.get("/app/").status_code == 200
    assert client.get(f"/groups/{g['id']}/payments").json() == []


# ---------- Snippe ----------

import hashlib  # noqa: E402
import hmac  # noqa: E402
import json as _json  # noqa: E402
import time  # noqa: E402

from app.services import snippe_client  # noqa: E402


class FakeSnippe:
    """Minimal stand-in for the Snippe /v1/payments API (raw, un-normalised responses)."""

    def __init__(self):
        self.payments, self.requests, self.pushes = {}, [], []

    def request(self, method, path, json=None, idempotency_key=None):
        self.requests.append((method, path, json, idempotency_key))
        if method == "POST" and path == "/v1/payments":
            ref = f"ref-{len(self.payments) + 1}"
            self.payments[ref] = {"reference": ref, "status": "pending", "metadata": json["metadata"],
                                  "amount": {"value": json["details"]["amount"], "currency": "TZS"}}
            return dict(self.payments[ref])
        if method == "GET" and path.startswith("/v1/payments/"):
            ref = path.rsplit("/", 1)[1]
            if ref not in self.payments:
                raise snippe_client.SnippeError(404, "not_found")
            return dict(self.payments[ref])
        if method == "POST" and path.endswith("/push"):
            self.pushes.append(path.split("/")[3])
            return {}
        raise AssertionError(f"unexpected {method} {path}")


@pytest.fixture
def snippe(monkeypatch, fresh_db):
    # Undo the Tembo fakes so calls go through the real Snippe client code.
    monkeypatch.undo()
    fake = FakeSnippe()
    fake.sms = []
    monkeypatch.setattr(settings, "NEBIUS_API_KEY", "")
    monkeypatch.setattr(settings, "PAYMENT_PROVIDER", "snippe")
    monkeypatch.setattr(settings, "SNIPPE_API_KEY", "snp_test")
    monkeypatch.setattr(settings, "SNIPPE_CUSTOMER_EMAIL", "owner@example.com")
    monkeypatch.setattr(settings, "SNIPPE_WEBHOOK_SECRET", "whsec_test")
    monkeypatch.setattr(settings, "SNIPPE_WEBHOOK_URL", "https://example.com/webhooks/snippe")
    monkeypatch.setattr(snippe_client, "_request", fake.request)
    monkeypatch.setattr(notification_service, "send_sms",
                        lambda phone, msg: fake.sms.append((phone, msg)) or {"sent": True, "job_id": "j", "error": None})
    return fake


def _signed(body: dict, secret="whsec_test", ts=None):
    raw = _json.dumps(body).encode()
    ts = str(ts or int(time.time()))
    sig = hmac.new(secret.encode(), ts.encode() + b"." + raw, hashlib.sha256).hexdigest()
    return raw, {"X-Webhook-Timestamp": ts, "X-Webhook-Signature": sig, "Content-Type": "application/json"}


def test_snippe_request_shape(snippe):
    g = make_campaign(amounts=(500,), phones=["255797522868"])
    r = client.post("/payments/initiate", json={"group_id": g["id"], "phone_number": "255797522868"})
    assert r.status_code == 200, r.text
    method, path, body, key = snippe.requests[0]
    assert (method, path) == ("POST", "/v1/payments")
    assert len(key) <= 30  # Snippe rejects longer idempotency keys (PAY_001)
    assert body["payment_type"] == "mobile" and body["details"] == {"amount": 500, "currency": "TZS"}
    assert body["phone_number"] == "255797522868"
    assert body["customer"]["email"] == "owner@example.com" and body["customer"]["firstname"] == "C0"
    assert body["webhook_url"] == "https://example.com/webhooks/snippe"
    assert body["metadata"]["payment_id"] == r.json()["transaction_id"]
    assert r.json()["provider_reference"] == "ref-1" and r.json()["status"] == "INITIATED"


def test_snippe_signed_webhook_completes_payment(snippe):
    g = make_campaign(amounts=(1500,), phones=["255754000001"])
    pay = client.post("/payments/initiate", json={"group_id": g["id"], "phone_number": "255754000001"}).json()
    snippe.payments["ref-1"]["status"] = "completed"
    event = {"id": "evt_1", "type": "payment.completed",
             "data": {"reference": "ref-1", "status": "completed", "amount": {"value": 1500, "currency": "TZS"}}}

    raw, headers = _signed(event, secret="wrong")
    assert client.post("/webhooks/snippe", content=raw, headers=headers).status_code == 400
    raw, headers = _signed(event, ts=int(time.time()) - 600)  # replayed / stale
    assert client.post("/webhooks/snippe", content=raw, headers=headers).status_code == 400

    raw, headers = _signed(event)
    r = client.post("/webhooks/snippe", content=raw, headers=headers)
    assert r.status_code == 200 and r.json()["status"] == "SUCCESS"
    assert client.get(f"/payments/{pay['transaction_id']}/status").json()["status"] == "SUCCESS"
    assert client.get(f"/groups/{g['id']}").json()["total_collected"] == 1500
    # Duplicate delivery: no double count, no second confirmation SMS.
    client.post("/webhooks/snippe", content=raw, headers=headers)
    assert client.get(f"/groups/{g['id']}").json()["total_collected"] == 1500
    assert len(receipts(snippe.sms)) == 1 and "Tumepokea 1,500 TZS" in receipts(snippe.sms)[0][1]


def test_snippe_webhook_cannot_fake_success(snippe):
    g = make_campaign(amounts=(1500,), phones=["255754000001"])
    client.post("/payments/initiate", json={"group_id": g["id"], "phone_number": "255754000001"})
    # Correctly signed, but Snippe itself still says pending -> nothing recorded.
    raw, headers = _signed({"id": "evt_2", "type": "payment.completed", "data": {"reference": "ref-1"}})
    r = client.post("/webhooks/snippe", content=raw, headers=headers).json()
    assert r["status"] == "INITIATED"
    assert client.get(f"/groups/{g['id']}").json()["total_collected"] == 0 and receipts(snippe.sms) == []


def test_snippe_reminder_repushes_pending_payment(snippe):
    g = make_campaign(amounts=(1000,), phones=["255797522868"])
    first = client.post(f"/groups/{g['id']}/remind").json()
    assert first["pushed"] == 1 and len(snippe.payments) == 1
    second = client.post(f"/groups/{g['id']}/remind").json()
    assert second["results"][0]["repushed"] is True
    assert snippe.pushes == ["ref-1"] and len(snippe.payments) == 1  # same payment, no new charge


def test_snippe_minimum_and_failure(snippe):
    r = client.post("/groups/create", json={"title": "t", "total_amount": 800, "participants": [
        {"name": "a", "phone_number": "255754000001"}, {"name": "b", "phone_number": "255754000002"}]})
    r = client.post("/payments/initiate", json={"group_id": r.json()["id"], "phone_number": "255754000001"})
    assert r.status_code == 400 and "angalau 500" in r.json()["detail"]
    g = make_campaign(amounts=(700,), phones=["255754000009"])
    client.post("/payments/initiate", json={"group_id": g["id"], "phone_number": "255754000009"})
    snippe.payments["ref-1"]["status"] = "failed"
    tx = client.get(f"/groups/{g['id']}").json()
    s = client.post("/payments/initiate", json={"group_id": g["id"], "phone_number": "255754000009"})
    assert s.status_code == 200  # failed attempt is detected and a new one allowed
    assert receipts(snippe.sms) == [] and tx["total_collected"] == 0


def test_snippe_error_reported(snippe, monkeypatch):
    def boom(*a, **k):
        raise snippe_client.SnippeError(401, "unauthorized", "invalid or missing API key")
    monkeypatch.setattr(snippe_client, "_request", boom)
    g = make_campaign(amounts=(1000,), phones=["255754000001"])
    r = client.post("/payments/initiate", json={"group_id": g["id"], "phone_number": "255754000001"})
    assert r.status_code == 502 and r.json()["detail"]["provider_reason"] == "unauthorized"
    assert r.json()["detail"]["message"].startswith("Snippe imekataa")


# ---------- SMS notifications (Briq) ----------

def test_debt_created_sms_and_log(fresh_db):
    r = client.post("/groups/create", json={"title": "Ada ya shule", "total_amount": 3000, "notify_customers": True,
        "participants": [{"name": "Asha Ali", "phone_number": "0754000001", "amount_due": 2000},
                         {"name": "Baraka", "phone_number": "0684000002", "amount_due": 1000}]})
    assert r.status_code == 200 and "wateja 2 kati ya 2" in r.json()["message"]
    assert len(fresh_db.sms) == 2 and "unachodaiwa: 2,000 TZS" in fresh_db.sms[0][1]
    log = client.get(f"/groups/{r.json()['id']}/notifications").json()
    assert {n["kind"] for n in log} == {"debt_created"} and all(n["sent"] for n in log)
    assert all(len(n["message"]) <= 160 for n in log)


def test_no_sms_on_create_by_default(fresh_db):
    make_campaign()
    assert fresh_db.sms == []


def test_sms_only_reminder_to_selected_customer(fresh_db):
    g = make_campaign()
    target = g["participants"][1]["id"]
    r = client.post(f"/groups/{g['id']}/remind", json={"method": "sms", "participant_ids": [target]}).json()
    assert r["method"] == "sms" and r["sms_sent"] == 1
    assert of_kind(fresh_db.sms, "kumbusho") == ["255684000002"]
    assert fresh_db.collections == {}  # SMS reminder never creates a payment


def test_both_reminder_sends_sms_and_prompt(fresh_db):
    g = make_campaign(amounts=(2000,), phones=["255754000001"])
    r = client.post(f"/groups/{g['id']}/remind", json={"method": "both"}).json()
    assert r["pushed"] == 1 and r["results"][0]["sms_sent"] is True
    assert of_kind(fresh_db.sms, "kumbusho") == ["255754000001"]
    assert of_kind(fresh_db.sms, "tumekutumia ombi") == []  # only the reminder SMS + the prompt
    assert len(fresh_db.collections) == 1


def test_partial_payment_receipt_shows_balance(fresh_db):
    g = make_campaign(amounts=(5000,), phones=["255754000001"])
    db = SessionLocal()
    from app.models.participant import Participant
    p = db.get(Participant, g["participants"][0]["id"])
    p.amount_paid = 2000  # earlier partial payment
    db.commit()
    db.close()
    _pay(fresh_db, g["id"], "255754000001")
    assert "Deni limekamilika" in receipts(fresh_db.sms)[-1][1]


def test_failed_sms_delivery_is_logged_not_raised(fresh_db, monkeypatch):
    monkeypatch.setattr(notification_service, "send_sms",
                        lambda ph, m: {"sent": False, "job_id": None, "error": "HTTP 401: UNAUTHORIZED"})
    g = make_campaign(amounts=(2000,), phones=["255754000001"])
    r = client.post(f"/groups/{g['id']}/remind", json={"method": "sms"}).json()
    assert r["sms_sent"] == 0 and r["results"][0]["error"] == "HTTP 401: UNAUTHORIZED"
    log = client.get(f"/groups/{g['id']}/notifications").json()
    assert log[0]["sent"] is False and "401" in log[0]["error"]


# ---------- Daily business journal, P&L and Muha (AI) ----------

from datetime import date as _date  # noqa: E402

from app.services import ai_service, journal_service  # noqa: E402


def _fake_ai(monkeypatch, reply):
    calls = []

    def fake_chat(messages, max_tokens=2500, temperature=0.3):
        calls.append(messages)
        return (reply, None) if reply else (None, "offline")
    monkeypatch.setattr(ai_service, "chat", fake_chat)
    return calls


def test_ai_reads_note_into_entries(monkeypatch):
    calls = _fake_ai(monkeypatch, 'Sawa:\n{"entries": ['
        '{"kind": "sale", "description": "Mchele kilo 20", "quantity": 20, "unit_price": 3000, "amount": null},'
        '{"kind": "purchase", "description": "Sukari", "quantity": null, "unit_price": null, "amount": 100000},'
        '{"kind": "expense", "description": "Nauli", "amount": 5000},'
        '{"kind": "collection", "description": "Juma amelipa deni", "amount": 10000},'
        '{"kind": "credit_sale", "description": "Neema mafuta", "amount": null},'
        '{"kind": "gift", "description": "not a kind", "amount": 1}]}')
    r = client.post("/business/journal/parse", json={"note": "Leo nimeuza mchele kilo 20 kwa elfu 3..."}).json()
    assert r["source"] == "ai" and "Leo nimeuza" in calls[0][0]["content"]
    e = r["entries"]
    assert [x["kind"] for x in e] == ["sale", "purchase", "expense", "collection", "credit_sale"]  # unknown kind dropped
    assert e[0]["amount"] == 60000  # quantity x unit_price computed by the app, not the AI
    assert e[4]["amount"] is None and e[4]["needs_amount"] is True  # never guessed


def test_parse_when_ai_offline(monkeypatch):
    _fake_ai(monkeypatch, None)
    r = client.post("/business/journal/parse", json={"note": "nimeuza vitu"}).json()
    assert r["entries"] == [] and r["source"] == "unavailable"


def test_daily_profit_and_loss_and_alerts(fresh_db, monkeypatch):
    _fake_ai(monkeypatch, None)
    d = "2026-11-20"
    for day, sales, exp in [("2026-11-17", 50000, 10000), ("2026-11-18", 60000, 10000), ("2026-11-19", 55000, 10000)]:
        client.post("/business/entries", json={"entry_date": day, "entries": [
            {"kind": "sale", "description": "Mauzo", "amount": sales},
            {"kind": "expense", "description": "Nauli", "amount": exp}]})
    r = client.post("/business/entries", json={"entry_date": d, "source": "ai", "entries": [
        {"kind": "sale", "description": "Mauzo", "amount": 20000},
        {"kind": "collection", "description": "Juma deni", "amount": 5000},
        {"kind": "purchase", "description": "Sukari", "amount": 40000},
        {"kind": "expense", "description": "Umeme", "amount": 30000},
        {"kind": "credit_sale", "description": "Neema", "amount": 25000}]}).json()
    assert r["saved"] == 5
    rep = client.get(f"/business/daily?date={d}").json()
    f = rep["figures"]
    assert (f["cash_in"], f["cash_out"], f["net"], f["credit_given"]) == (25000, 70000, -45000, 25000)
    joined = " ".join(rep["alerts"])
    assert "hasara" in joined and "Gharama" in joined and "Mauzo" in joined and "mkopo" in joined
    assert len(rep["last_7_days"]) == 7 and rep["week_totals"]["net"] == -45000 + 135000
    s = client.get(f"/business/daily/summary?date={d}").json()
    assert s["source"] == "template" and "hasara" in s["text"]


def test_app_payments_count_as_collections(fresh_db):
    g = make_campaign(amounts=(5000,), phones=["255754000001"])
    _pay(fresh_db, g["id"], "255754000001")
    f = client.get("/business/daily").json()["figures"]
    assert f["app_collections"] == 5000 and f["cash_in"] == 5000


def test_delete_entry():
    r = client.post("/business/entries", json={"entries": [{"kind": "expense", "description": "x", "amount": 100}]}).json()
    assert client.delete(f"/business/entries/{r['ids'][0]}").status_code == 200
    assert client.delete(f"/business/entries/{r['ids'][0]}").status_code == 404


def test_invalid_entry_rejected():
    assert client.post("/business/entries", json={"entries": [{"kind": "theft", "description": "x", "amount": 1}]}).status_code == 422
    assert client.post("/business/entries", json={"entries": [{"kind": "sale", "description": "x", "amount": -5}]}).status_code == 422


def test_ask_muha_uses_business_data(monkeypatch):
    calls = _fake_ai(monkeypatch, "Faida ya wiki hii ni 15,000 TZS.")
    client.post("/business/entries", json={"entries": [{"kind": "sale", "description": "Mauzo", "amount": 15000}]})
    r = client.post("/business/ask", json={"question": "Nimepata faida kiasi gani wiki hii?",
                                           "history": [{"role": "user", "content": "Habari"}, {"role": "assistant", "content": "Habari!"}]}).json()
    assert r["source"] == "ai" and r["answer"].startswith("Faida")
    system = calls[0][0]["content"]
    assert "Muha" in system and '"cash_in": 15000' in system  # answers grounded in computed data
    assert calls[0][-1]["content"] == "Nimepata faida kiasi gani wiki hii?" and len(calls[0]) == 4


def test_ask_muha_offline_fallback_is_kiswahili(monkeypatch):
    _fake_ai(monkeypatch, None)
    r = client.post("/business/ask", json={"question": "Habari?"}).json()
    assert r["source"] == "template" and "Muha hapatikani" in r["answer"]
