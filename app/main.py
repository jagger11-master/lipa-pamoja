"""LipaPamoja FastAPI application."""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.routes.group_routes import router as group_router
from app.routes.payment_routes import router as payment_router
from app.routes.webhook_routes import router as webhook_router

app = FastAPI(
    title="LipaPamoja API",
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


@app.get("/")
def root():
    """Health check."""
    return {"status": "ok", "service": "LipaPamoja API"}


@app.get("/health")
def health():
    """Health endpoint."""
    return {"status": "healthy"}
