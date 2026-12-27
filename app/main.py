import json
import os
import threading
from pathlib import Path
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, Response

from app.config import ALLOWED_ORIGINS, PUBLIC_AI_API_URL
from app.database import engine, Base, SessionLocal
from app.models import RegulatoryRule, UserAccount
from app.engines.regulatory_engine import FDA_CDSCO_RULES
from app.security import create_salted_password
from app.api import cases, documents, regulatory, findings, audit, reports, analytical, admin_rules, gateway, suite, batching, cdsco, anda

# Initialize Database Schema
Base.metadata.create_all(bind=engine)


def ensure_module_domain_columns():
    """Safely add module_domain column to existing SQLite tables if missing."""
    from sqlalchemy import text
    tables = ["verification_cases", "documents", "findings", "audit_logs"]
    with engine.begin() as conn:
        for tbl in tables:
            cols = [row[1] for row in conn.execute(text(f"PRAGMA table_info({tbl})")).fetchall()]
            if "module_domain" not in cols:
                conn.execute(text(f"ALTER TABLE {tbl} ADD COLUMN module_domain VARCHAR(30) NOT NULL DEFAULT 'REGULATORY'"))
                conn.execute(text(f"CREATE INDEX IF NOT EXISTS ix_{tbl}_module_domain ON {tbl}(module_domain)"))
        # Backfill strict 3-way domain split: BATCHING, ANDA, CDSCO
        conn.execute(text(
            "UPDATE documents SET module_domain = 'BATCHING' "
            "WHERE id IN (SELECT document_id FROM batch_module_documents)"
        ))
        conn.execute(text(
            "UPDATE documents SET module_domain = 'ANDA' "
            "WHERE id IN (SELECT document_id FROM anda_module_documents)"
        ))
        conn.execute(text(
            "UPDATE audit_logs SET module_domain = 'BATCHING' "
            "WHERE entity_name IN ('BatchProductProject', 'BatchRegistration', 'BatchModuleDocument') "
            "OR action LIKE 'BATCH_%'"
        ))
        conn.execute(text(
            "UPDATE audit_logs SET module_domain = 'ANDA' "
            "WHERE entity_name IN ('ANDAProject', 'ANDAModuleDocument') "
            "OR action LIKE '%ANDA%'"
        ))
        for tbl in tables:
            conn.execute(text(f"UPDATE {tbl} SET module_domain = 'CDSCO' WHERE module_domain = 'REGULATORY'"))
        audit_cols = [row[1] for row in conn.execute(text("PRAGMA table_info(audit_logs)")).fetchall()]
        if "prev_hash" not in audit_cols:
            conn.execute(text("ALTER TABLE audit_logs ADD COLUMN prev_hash VARCHAR(64)"))
        if "row_hash" not in audit_cols:
            conn.execute(text("ALTER TABLE audit_logs ADD COLUMN row_hash VARCHAR(64)"))


ensure_module_domain_columns()

# Seed Regulatory Rules if table is empty
def seed_regulatory_rules():
    db = SessionLocal()
    try:
        count = db.query(RegulatoryRule).count()
        if count == 0:
            for r in FDA_CDSCO_RULES:
                db.add(RegulatoryRule(
                    authority=r["authority"],
                    regulation_code=r["regulation_code"],
                    title=r["title"],
                    section=r["section"],
                    document_type_applied=r["document_type_applied"],
                    requirement_text=r["requirement_text"],
                    mandatory_fields=r["mandatory_fields"],
                    severity_if_missing=r["severity_if_missing"],
                    is_active=True
                ))
            db.commit()
    finally:
        db.close()


seed_regulatory_rules()


def seed_default_users():
    db = SessionLocal()
    try:
        if db.query(UserAccount).count() == 0:
            admin_pw = os.environ.get("ADVERSEIQ_ADMIN_PASSWORD", "admin123")
            analyst_pw = os.environ.get("ADVERSEIQ_USER_PASSWORD", "analyst123")
            s1, h1 = create_salted_password(admin_pw)
            s2, h2 = create_salted_password(analyst_pw)
            db.add(UserAccount(
                username="admin",
                email="admin_regulatory_lead@adversiq.local",
                role="admin",
                salt=s1,
                password_hash=h1,
            ))
            db.add(UserAccount(
                username="analyst",
                email="qa_analyst@adversiq.local",
                role="user",
                salt=s2,
                password_hash=h2,
            ))
            db.commit()
    finally:
        db.close()


seed_default_users()

seed_regulatory_rules()


def seed_default_users():
    db = SessionLocal()
    try:
        if db.query(UserAccount).count() == 0:
            admin_pw = os.environ.get("ADVERSEIQ_ADMIN_PASSWORD", "admin123")
            analyst_pw = os.environ.get("ADVERSEIQ_USER_PASSWORD", "analyst123")
            s1, h1 = create_salted_password(admin_pw)
            s2, h2 = create_salted_password(analyst_pw)
            db.add(UserAccount(
                username="admin",
                email="admin_regulatory_lead@adversiq.local",
                role="admin",
                salt=s1,
                password_hash=h1,
            ))
            db.add(UserAccount(
                username="analyst",
                email="qa_analyst@adversiq.local",
                role="user",
                salt=s2,
                password_hash=h2,
            ))
            db.commit()
    finally:
        db.close()


seed_default_users()

app = FastAPI(
    title="AdversIQ Pro - Pharmaceutical Verification Platform",
    description="Web-based regulatory and laboratory data verification platform for HPLC, TLC, and Cross-Document validation.",
    version="1.0.0"
)

def _warmup_rag():
    try:
        from app.engines.knowledge_base import _load_index
        from app.engines.embedding_client import EMBEDDING_PROVIDER, _get_local_embedder
        _load_index()
        if EMBEDDING_PROVIDER == "local":
            _get_local_embedder()
    except Exception:
        pass

@app.on_event("startup")
def startup_warmup():
    threading.Thread(target=_warmup_rag, daemon=True).start()

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_origin_regex=r"https://.*\.vercel\.app",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# API Routers
app.include_router(gateway.router)
app.include_router(cases.router, prefix="/api/v1")
app.include_router(documents.router, prefix="/api/v1")
app.include_router(regulatory.router, prefix="/api/v1")
app.include_router(findings.router, prefix="/api/v1")
app.include_router(audit.router, prefix="/api/v1")
app.include_router(reports.router, prefix="/api/v1")
app.include_router(analytical.router, prefix="/api/v1")
app.include_router(admin_rules.router, prefix="/api/v1")
app.include_router(suite.router, prefix="/api/v1")
app.include_router(batching.router, prefix="/api/v1")
app.include_router(cdsco.router, prefix="/api/v1")
app.include_router(anda.router, prefix="/api/v1")

# Static frontend assets
STATIC_DIR = Path(__file__).resolve().parent / "static"
STATIC_DIR.mkdir(exist_ok=True)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

@app.get("/config.js")
def frontend_runtime_config():
    """Serves runtime API endpoint configuration without exposing any secrets."""
    api_url = PUBLIC_AI_API_URL.rstrip("/")
    if os.environ.get("VERCEL") and "trycloudflare.com" in api_url and os.environ.get("FORCE_EXTERNAL_API_URL") != "true":
        api_url = ""
    cfg = {"API_URL": api_url}
    js = f"window.__ADVERSEIQ_CONFIG__ = {json.dumps(cfg)};"
    return Response(content=js, media_type="application/javascript")

@app.get("/api/v1/health")
def health_check():
    from app.engines.llm_client import is_ai_available
    from app.engines.knowledge_base import get_knowledge_stats
    from app.config import AI_MODE
    return {
        "status": "ok",
        "ai_mode": AI_MODE,
        "ai_engine": is_ai_available(timeout=1.5),
        "knowledge_base": get_knowledge_stats()
    }


@app.get("/")
def read_root():
    index_file = STATIC_DIR / "index.html"
    if index_file.exists():
        return FileResponse(str(index_file))
    return {"message": "AdversIQ Pro API running. Access frontend at /static/index.html or API docs at /docs"}
