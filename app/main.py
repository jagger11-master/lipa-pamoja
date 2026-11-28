"""One Trust FastAPI application."""
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.config import settings

from app.routes.business_routes import router as business_router
from app.routes.group_routes import router as group_router
from app.routes.payment_routes import router as payment_router
from app.routes.webhook_routes import router as webhook_router

app = FastAPI(
    title="One Trust API",
    description="Payment splitting platform for Tanzania - split bills and pay via mobile money",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(group_router)
app.include_router(payment_router)
app.include_router(webhook_router)
app.include_router(business_router)

# Business dashboard (single page, served at /app)
FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
app.mount("/app", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")


@app.get("/", include_in_schema=False)
def root():
    """Open the business dashboard."""
    return RedirectResponse("/app/")


@app.get("/health")
def health():
    """Health endpoint (also tells the dashboard which payment provider is active)."""
    return {"status": "healthy", "payment_provider": settings.PAYMENT_PROVIDER}
