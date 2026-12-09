import os
import logging
from pathlib import Path
from uuid import uuid4
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from fastapi.responses import RedirectResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.exceptions import HTTPException
from mysql.connector import errors as mysql_errors
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware
from app.config import settings

STATIC_DIR = str(Path(__file__).resolve().parent.parent / "static")
logging.basicConfig(level=logging.INFO,format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger=logging.getLogger("lpg")

from app.auth.routes       import router as auth_router
from app.consumers.routes  import router as consumers_router
from app.agencies.routes   import router as agencies_router
from app.bookings.routes   import router as bookings_router
from app.supply.routes     import router as supply_router
from app.allocation.routes import router as allocation_router
from app.admin.routes      import router as admin_router
from app.support.routes    import router as support_router
from app.delivery_agents.routes import router as delivery_agents_router
from app.invoices.routes import router as invoices_router

try:
    from app.qr.routes import router as qr_router
    HAS_QR = True
except ImportError as e:
    print(f"QR import failed: {e}")
    HAS_QR = False

app = FastAPI(title="LPG Distribution System")
if settings.trust_proxy_headers:
    hosts = [h.strip() for h in settings.trusted_proxy_hosts.split(",") if h.strip()] or ["127.0.0.1"]
    app.add_middleware(ProxyHeadersMiddleware, trusted_hosts=hosts if "*" not in hosts else "*")
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["GET","POST","PUT","PATCH","DELETE"], allow_headers=["Authorization","Content-Type","Idempotency-Key"])
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


app.include_router(auth_router)
app.include_router(consumers_router)
app.include_router(agencies_router)
app.include_router(bookings_router)
app.include_router(supply_router)
app.include_router(allocation_router)
app.include_router(admin_router)
app.include_router(support_router)
app.include_router(delivery_agents_router)
app.include_router(invoices_router)
from app.auth.reset import router as reset_router
from app.core.routes import router as notifications_router
app.include_router(reset_router)
app.include_router(notifications_router)
from app.admin.operations import router as operations_router
app.include_router(operations_router)
from app.payments.routes import router as payments_router
app.include_router(payments_router)
from app.documents.routes import router as documents_router
app.include_router(documents_router)
if HAS_QR:
    app.include_router(qr_router)


# ─── Security Headers & DB Session Middleware ───
@app.middleware("http")
async def security_and_db_session_middleware(request: Request, call_next):
    request.state.request_id=str(uuid4())
    if request.method == "POST" and request.url.path.rstrip("/") == "/documents":
        length=request.headers.get("content-length","")
        if not length.isdigit():
            response=JSONResponse({"detail":"Document uploads require a bounded Content-Length."},status_code=411)
        elif int(length)>5*1024*1024:
            response=JSONResponse({"detail":"Upload request exceeds 5 MiB; choose a photo below 4 MiB."},status_code=413)
        else:
            response=await call_next(request)
    else:
        response = await call_next(request)
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["X-Request-ID"] = request.state.request_id
    response.headers["Permissions-Policy"] = "geolocation=(self), camera=(self), microphone=()"
    if request.headers.get("authorization"):
        response.headers["Cache-Control"]="no-store"
    elif any(kind in response.headers.get("content-type","") for kind in ("text/html","javascript","text/css")):
        response.headers["Cache-Control"]="no-cache"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; base-uri 'self'; object-src 'none'; frame-ancestors 'none'; "
        "script-src 'self' https://unpkg.com https://cdn.jsdelivr.net https://checkout.razorpay.com; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com https://unpkg.com https://cdn.jsdelivr.net; "
        "font-src 'self' https://fonts.gstatic.com https://cdn.jsdelivr.net; "
        "img-src 'self' data: blob: https://unpkg.com https://*.tile.openstreetmap.org https://*.basemaps.cartocdn.com https://*.razorpay.com; "
        "connect-src 'self' https://cdn.jsdelivr.net https://*.razorpay.com; "
        "frame-src https://api.razorpay.com https://checkout.razorpay.com;"
    )
    return response


# ─── Health / Keep-alive (also warms DB on first hit after cold start) ───
@app.get("/health")
async def health():
    return {"status":"ok","service":"lpg-distribution","payment_mode":settings.payment_mode}

# ─── Non-blocking DB warmup on startup ───
@app.get("/health/ready")
def readiness():
    from app.database import health_check
    ready=health_check()
    return JSONResponse({"status":"ready" if ready else "unavailable","database":ready},status_code=200 if ready else 503)


@app.exception_handler(mysql_errors.Error)
async def database_error(request,exc):
    logger.error("Database request failed request_id=%s error_code=%s",getattr(request.state,"request_id",""),getattr(exc,"errno",None))
    return JSONResponse({"detail":"Database unavailable or migration required. Contact your administrator.","request_id":getattr(request.state,"request_id",None)},status_code=503)


@app.exception_handler(HTTPException)
async def http_error(request,exc):
    detail=exc.detail if exc.status_code<500 else "The request could not be completed. Contact your administrator with the request ID."
    return JSONResponse({"detail":detail,"request_id":getattr(request.state,"request_id",None)},status_code=exc.status_code,headers=exc.headers)


@app.exception_handler(ValueError)
async def validation_error(request,exc):
    return JSONResponse({"detail":str(exc)},status_code=400)


# ─── Pages ───

@app.get("/", response_class=HTMLResponse)
async def home_page(request: Request):
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))

@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    return FileResponse(os.path.join(STATIC_DIR, "login.html"))

@app.get("/reset-password", response_class=HTMLResponse)
async def reset_password_page():
    return FileResponse(os.path.join(STATIC_DIR, "reset-password.html"))

@app.get("/register", response_class=HTMLResponse)
async def register_page(request: Request):
    return FileResponse(os.path.join(STATIC_DIR, "register.html"))

@app.get("/dashboard", response_class=HTMLResponse)
async def dashboard(request: Request):
    return FileResponse(os.path.join(STATIC_DIR, "dashboard.html"))

@app.get("/consumer-portal", response_class=HTMLResponse)
async def consumer_portal(request: Request):
    return FileResponse(os.path.join(STATIC_DIR, "consumer.html"))

@app.get("/consumers-page", response_class=HTMLResponse)
async def consumers_page(request: Request):
    return RedirectResponse("/consumers-page-admin",status_code=307)

@app.get("/agencies-page", response_class=HTMLResponse)
async def agencies_page(request: Request):
    return FileResponse(os.path.join(STATIC_DIR, "agencies.html"))

@app.get("/bookings-page", response_class=HTMLResponse)
async def bookings_page(request: Request):
    return FileResponse(os.path.join(STATIC_DIR, "bookings.html"))

@app.get("/supply-page", response_class=HTMLResponse)
async def supply_page(request: Request):
    return FileResponse(os.path.join(STATIC_DIR, "supply.html"))

@app.get("/allocation-page", response_class=HTMLResponse)
async def allocation_page(request: Request):
    return FileResponse(os.path.join(STATIC_DIR, "allocation.html"))

@app.get("/allocation-lab", response_class=HTMLResponse)
async def allocation_lab(request: Request):
    return RedirectResponse("/simulator-page",status_code=307)

@app.get("/qr-page", response_class=HTMLResponse)
async def qr_page(request: Request):
    return FileResponse(os.path.join(STATIC_DIR, "qr.html"))

@app.get("/reports-page", response_class=HTMLResponse)
async def reports_page(request: Request):
    return FileResponse(os.path.join(STATIC_DIR, "reports.html"))

@app.get("/policies-page", response_class=HTMLResponse)
async def policies_page(request: Request):
    return FileResponse(os.path.join(STATIC_DIR, "policies.html"))

@app.get("/invoices-page", response_class=HTMLResponse)
async def invoices_page(request: Request):
    return FileResponse(os.path.join(STATIC_DIR, "invoices.html"))


@app.get('/consumers-page-admin', response_class=HTMLResponse)
async def consumers_page_admin(request: Request):
    return FileResponse(os.path.join(STATIC_DIR, 'consumers.html'))

@app.get("/delivery-portal", response_class=HTMLResponse)
async def delivery_portal(request: Request):
    return FileResponse(os.path.join(STATIC_DIR, "delivery.html"))

@app.get("/agents-page", response_class=HTMLResponse)
async def agents_page(request: Request):
    return FileResponse(os.path.join(STATIC_DIR, "agents.html"))

@app.get("/simulator-page", response_class=HTMLResponse)
async def simulator_page(request: Request):
    return FileResponse(os.path.join(STATIC_DIR, "simulator.html"))
