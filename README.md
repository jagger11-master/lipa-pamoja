# One Trust API

AI-powered payment collection and financial intelligence for small businesses in Tanzania.
Businesses create collection campaigns, request mobile-money payments from customers
(Tembo), send SMS reminders (Briq), and see which customers are likely to pay and how much
the campaign is expected to collect.

## Tech Stack

- **Python 3.11+**, **FastAPI**, **SQLAlchemy**, **Alembic**, **Uvicorn**
- **PostgreSQL** (production) or **SQLite** (local)
- **Tembo** MoMo Collection v2 — mobile-money payments (USSD push)
- **Briq (Karibu)** — SMS
- **Nebius Token Factory** (DeepSeek V4.1 Flash) — explains model results in plain language

## Installation

```bash
cd lipa-pamoja
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env        # then fill in your credentials
.venv/bin/alembic upgrade head
```

## Run (backend + dashboard together)

```bash
./run.sh
```

One process serves both the API and the dashboard, so starting the backend starts the
frontend too. The script creates the virtualenv if needed, applies database migrations and
starts the server.

- Dashboard: http://localhost:8000/ (served from `frontend/index.html`)
- Swagger docs: http://localhost:8000/docs

The dashboard calls the API on the same address it was loaded from, and its header shows
"● Connected" (or "▲ Backend offline") with the active payment provider.

## Run Tests

```bash
.venv/bin/python -m pytest tests -q
```

Tests replace Tembo, Briq and Nebius with in-test fakes; the application code has no mocks.

## Environment Variables

| Variable | Description |
|---|---|
| `DATABASE_URL` | SQLite or PostgreSQL connection string |
| `APP_BASE_URL` | Public base URL of this API |
| `PAYMENT_PROVIDER` | `snippe` (default) or `tembo` |
| `SNIPPE_API_KEY` | Snippe API key (`snp_...`, needs `collection:read` + `collection:create`) |
| `SNIPPE_WEBHOOK_SECRET` | Snippe webhook signing key (Dashboard → Settings → Webhook Secret) |
| `SNIPPE_CUSTOMER_EMAIL` | Email sent as `customer.email` (Snippe requires one) |
| `SNIPPE_WEBHOOK_URL` | Optional public HTTPS URL (default `APP_BASE_URL/webhooks/snippe`) |
| `TEMBO_BASE_URL` | `https://sandbox.temboplus.com/tembo` or `https://api.temboplus.com/tembo` |
| `TEMBO_ACCOUNT_ID` / `TEMBO_SECRET_KEY` | Tembo partner credentials (`x-account-id` / `x-secret-key`) |
| `TEMBO_CALLBACK_URL` | Optional public HTTPS callback URL (default `APP_BASE_URL/webhooks/payment`) |
| `BRIQ_BASE_URL` / `BRIQ_API_KEY` / `BRIQ_SENDER_ID` | Briq SMS settings (sender ID must be approved by Briq) |
| `NEBIUS_API_KEY` / `NEBIUS_MODEL` | Nebius key and model ID, e.g. `deepseek-ai/DeepSeek-V4.1-Flash-1017` |
| `DEBUG` | Enable SQL echo |

## API Endpoints

| Method | Path | Purpose |
|---|---|---|
| POST | `/groups/create` | Create a campaign (custom `amount_due` per customer, or equal split) |
| GET | `/groups` | List campaigns |
| GET | `/groups/{group_id}` | Campaign details and participants |
| GET | `/groups/{group_id}/dashboard` | Totals, completion %, payment predictions, forecast, AI insight (`?lang=en\|sw`, `?include_insight=false`) |
| POST | `/groups/{group_id}/remind` | Remind unpaid customers. Body (optional): `{"method": "push" \| "sms" \| "both", "participant_ids": [...]}` — `push` = payment prompt + SMS notice (default), `sms` = Briq SMS reminder only |
| GET | `/groups/{group_id}/notifications` | Log of every SMS sent to customers (type, message, delivered or error) |
| GET | `/groups/{group_id}/payments` | All payment attempts for the campaign |
| POST | `/payments/initiate` | Send a real Tembo payment request (USSD push) to a customer |
| GET | `/payments/{transaction_id}/status` | Payment status, re-checked with Tembo while pending |
| GET | `/payments/{group_id}/qr` | QR code PNG for the campaign |
| POST | `/webhooks/snippe` | Snippe webhook (HMAC signature + timestamp checked, then re-fetched from Snippe) |
| POST | `/webhooks/payment` | Tembo callback (verified by re-fetching the collection from Tembo) |

### Create a campaign

```bash
curl -X POST http://localhost:8000/groups/create \
  -H "Content-Type: application/json" \
  -d '{
    "title": "Wholesale orders - week 48",
    "total_amount": 45000,
    "participants": [
      {"name": "Hoteli Baraka", "phone_number": "0754000101", "amount_due": 25000},
      {"name": "Mgahawa Juma", "phone_number": "0684000102", "amount_due": 15000},
      {"name": "Kiosk Neema",  "phone_number": "0654000103", "amount_due": 5000}
    ]
  }'
```

Omit `amount_due` for everyone to split `total_amount` equally.

### Request a payment

```bash
curl -X POST http://localhost:8000/payments/initiate \
  -H "Content-Type: application/json" \
  -d '{"group_id": "<group_id>", "phone_number": "255754000101"}'
```

The network (`channel`) is detected from the number; pass `"channel": "TZ-VODACOM-C2B"`
(or `TZ-AIRTEL-C2B`, `TZ-TIGO-C2B`, `TZ-HALOTEL-C2B`) to override. The customer approves on
their phone. Then poll:

```bash
curl http://localhost:8000/payments/<transaction_id>/status
```

## Muha — the AI business assistant

The dashboard is in Kiswahili and has three tabs: **Biashara ya Leo** (daily business),
**Makusanyo** (collections) and **Muulize Muha** (ask Muha).

| Capability | How it works |
|---|---|
| Daily notebook | The owner writes what happened ("Leo nimeuza mchele kilo 20 kwa elfu 3…"). Muha turns it into sales, purchases, expenses, debt collections and goods given on credit. The owner reviews and edits before anything is saved. |
| Daily profit & loss | Money in (sales + collections + in-app mobile-money payments) minus money out (purchases + expenses), per day and for the last 7 days. |
| Alerts | Loss day, expenses far above the recent average, sales below half the average, more given on credit than sold for cash. |
| Daily report | Muha explains the day in Kiswahili or English and suggests one action for tomorrow. |
| Ask Muha | Chat about the business; answers come only from the recorded data. |
| Collection forecast & advice | Per-customer chance of paying and expected collection for each campaign. |

Muha never produces the numbers: totals, profit/loss, alerts and predictions are computed by
the app, and Muha only reads notes and explains. If Nebius is unavailable, manual entry and
template text keep working.

| Method | Path | Purpose |
|---|---|---|
| POST | `/business/journal/parse` | Muha reads a note into entries (nothing saved) |
| POST | `/business/entries` | Save confirmed entries for a day |
| DELETE | `/business/entries/{id}` | Delete an entry |
| GET | `/business/daily?date=YYYY-MM-DD` | Day's profit & loss, alerts, entries, last 7 days |
| GET | `/business/daily/summary?date=&lang=sw\|en` | Muha's daily report |
| POST | `/business/ask` | Ask Muha (`{"question": "...", "history": [...]}`) |

## SMS notifications (Briq)

Customers get a Kiswahili SMS (one message, ≤160 characters) for:

| Event | When |
|---|---|
| New debt | On campaign creation, if `"notify_customers": true` |
| Debt reminder | `POST /groups/{id}/remind` with `method` `sms` or `both` |
| Payment prompt notice | Not sent by default — starting a payment notifies the customer once, with the PIN prompt only |
| Payment received (with remaining balance) | Automatically, once, when a payment succeeds |
| Payment failed / expired | Automatically, once, when a payment fails |

Every SMS — sent or failed — is logged and visible in the dashboard.

## How the payment safeguards work

- Only one payment request can be in progress per customer (`409` otherwise), so a customer
  cannot be charged twice.
- Tembo callbacks are not signed, so their content is never trusted: the collection is
  re-fetched from Tembo with our credentials, and its amount and reference must match.
- Final statuses never change; repeated callbacks are ignored.
- Tembo limits: 1,000–5,000,000 TZS per payment.

## How the prediction works

Uses only real records in the database — no synthetic data.

- A customer's outcome is known when they paid, or are still unpaid 14 days after the
  campaign started.
- With 20+ known outcomes (both paid and unpaid), a logistic regression is trained on them
  (features: previous campaigns, previous pay rate, failed payment attempts, amount, days open).
- Before that, each customer's chance is a Bayesian estimate from their own payment history.
- Forecast = collected so far + each customer's outstanding amount × their probability.
- Nebius only writes the plain-language explanation; it never produces the numbers. If Nebius
  is unavailable, a template sentence is returned (`"source": "template"`).

## License

MIT
