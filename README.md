# LipaPamoja API

Payment splitting platform backend for Tanzania. Split bills and pay via mobile money.

## Tech Stack

- **Python 3.11+**
- **FastAPI**
- **PostgreSQL**
- **SQLAlchemy**
- **Alembic**
- **Uvicorn**

## Installation

```bash
cd lipapamoja
pip install -r requirements.txt
cp .env.example .env
# Edit .env with your DATABASE_URL (PostgreSQL)
```

### Database Setup

**PostgreSQL:**
```bash
# Create database
createdb lipapamoja

# Run migrations
alembic upgrade head
```

**SQLite (quick local testing):**
```bash
# In .env:
DATABASE_URL=sqlite:///./lipapamoja.db

# Create tables
alembic upgrade head
```

> Note: For SQLite, change `postgresql` in `alembic.ini` sqlalchemy.url or use env override.

## Run Server

```bash
uvicorn app.main:app --reload
```

- API: http://localhost:8000
- Swagger docs: http://localhost:8000/docs
- ReDoc: http://localhost:8000/redoc

## API Endpoints

### 1. Create Group Bill
```bash
curl -X POST http://localhost:8000/groups/create \
  -H "Content-Type: application/json" \
  -d '{
    "title": "Apartment Rent",
    "total_amount": 400000,
    "participants": [
      {"name": "John", "phone_number": "255754000001"},
      {"name": "Amina", "phone_number": "255754000002"},
      {"name": "Peter", "phone_number": "255754000003"},
      {"name": "Mary", "phone_number": "255754000004"}
    ]
  }'
```

### 2. Get Group Status
```bash
curl http://localhost:8000/groups/{group_id}
```

### 3. Initiate Payment
```bash
curl -X POST http://localhost:8000/payments/initiate \
  -H "Content-Type: application/json" \
  -d '{
    "group_id": "<group_id>",
    "phone_number": "255754000001"
  }'
```

Save `provider_reference` from the response for webhook testing.

### 4. Generate QR Code
```bash
curl http://localhost:8000/payments/{group_id}/qr -o qr.png
```

### 5. Simulate Payment Webhook
```bash
curl -X POST http://localhost:8000/webhooks/payment \
  -H "Content-Type: application/json" \
  -d '{
    "provider_reference": "<provider_reference from initiate response>",
    "status": "SUCCESS"
  }'
```

### 6. Send Payment Reminder
```bash
curl -X POST http://localhost:8000/groups/{group_id}/remind
```

## Full Flow Test (Swagger UI)

1. **Create group:** POST `/groups/create` with title, total_amount, participants
2. Copy `id` from response
3. **Initiate payment:** POST `/payments/initiate` with group_id and a participant phone_number
4. Copy `provider_reference` from response
5. **Simulate success:** POST `/webhooks/payment` with provider_reference and status "SUCCESS"
6. **Check progress:** GET `/groups/{group_id}` — see updated paid_count and total_collected

## Environment Variables

| Variable       | Description                          |
|----------------|--------------------------------------|
| DATABASE_URL   | PostgreSQL connection string         |
| SMS_API_KEY    | (Optional) For BRIQ SMS              |
| TEMBO_API_KEY  | (Optional) For Tembo mobile money    |
| APP_BASE_URL   | Base URL for payment links           |
| DEBUG          | Enable SQL echo                      |

## License

MIT
