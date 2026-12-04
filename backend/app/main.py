"""FastAPI application entry point."""

import logging
import secrets

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.display_ws import router as display_ws_router
from app.api.router import api_router
from app.core.config import settings
from app.core.database import engine
from app.core.migration import run_migrations
import app.models  # noqa: F401  (registers all models on the metadata)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(
    title="BillFlow API",
    description="Smart Billing, CRM & Business Analytics for Indian SMBs",
    version=settings.APP_VERSION,
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router)
# Public display socket lives at the root path, outside /api/v1.
app.include_router(display_ws_router)

if settings.DESKTOP_MODE:
    from app.api.automatic_backup import router as backup_router
    app.include_router(backup_router,prefix=settings.API_PREFIX)
    from app.api.desktop import router as desktop_router
    app.include_router(desktop_router, prefix=settings.API_PREFIX)

    @app.middleware("http")
    async def private_desktop_transport(request: Request, call_next):
        if request.method == "OPTIONS":
            origin = request.headers.get("origin", "")
            if origin in settings.cors_origins_list:
                return JSONResponse({}, headers={
                    "Access-Control-Allow-Origin": origin,
                    "Access-Control-Allow-Methods": "GET, POST, PATCH, DELETE, OPTIONS",
                    "Access-Control-Allow-Headers": "Authorization, Content-Type, X-BillFlow-Desktop, X-Requested-With",
                    "Vary": "Origin",
                })
        if not settings.DESKTOP_TOKEN or not secrets.compare_digest(request.headers.get("x-billflow-desktop", ""), settings.DESKTOP_TOKEN):
            return JSONResponse({"detail": "Private desktop API"}, status_code=403)
        if request.url.path.startswith((settings.API_PREFIX + "/public", settings.API_PREFIX + "/webhooks")):
            return JSONResponse({"detail": "Use a hosted workspace for public integrations"}, status_code=404)
        return await call_next(request)


@app.on_event("startup")
def on_startup() -> None:
    if not settings.DESKTOP_MODE:
        run_migrations(engine)
    if settings.DESKTOP_MODE:
        from app.services.backup_service import BackupWorker
        from app.core.database import SessionLocal
        app.state.backup_worker=BackupWorker(engine,SessionLocal,settings.DESKTOP_DATA_DIR)
        app.state.backup_worker.start()
    logger.info("Database schema ready")


@app.get("/health", tags=["System"])
def health():
    return {"status": "ok", "app": settings.APP_NAME, "version": settings.APP_VERSION}


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    errors = []
    for err in exc.errors():
        loc = [str(x) for x in err.get("loc", []) if x != "body"]
        errors.append({"field": ".".join(loc), "message": err.get("msg", "Invalid value")})
    return JSONResponse(status_code=422, content={"detail": "Validation failed", "errors": errors})


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail}, headers=exc.headers)


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=500,
        content={"detail": "An unexpected error occurred. Please try again."},
    )


@app.on_event('shutdown')
def stop_backup_worker():
    if settings.DESKTOP_MODE and hasattr(app.state,'backup_worker'):
        app.state.backup_worker.stop()
