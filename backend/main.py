"""
Sage — FastAPI gateway.

I mount every agent, the audit middleware, CORS, and start the nightly
scanner. Each agent owns one domain and lives in its own file so I can
edit them independently without touching the others.

Copyright (c) 2026 Gaurav Singh Thakur. MIT License.
"""

import asyncio
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import text

import models
import auth
from demo_mode import demo_mode_enabled
from database import SessionLocal, engine, Base
from audit_middleware import AuditMiddleware

from agents import (
    auth_agent,
    students_agent,
    fees_agent,
    finance_agent,
    expenses_agent,
    reports_agent,
    tiles_agent,
    exams_agent,
    teachers_agent,
    assignments_agent,
    teacher_self_agent,
    student_self_agent,
    audit_agent,
    scanner_agent,
    ai_agent,
    records_agent,
    insights_agent,
    attendance_agent,
    timetable_agent,
    parents_agent,
    announcements_agent,
    config_agent,
)

SCHOOL_NAME = "Sage"
SCHOOL_SHORT = "SGE"

Base.metadata.create_all(bind=engine)


def _migrate():
    """Pick up new columns / tables added by newer versions without dropping data."""
    add_col = [
        ("users",    "status",                "VARCHAR DEFAULT 'active'"),
        ("users",    "can_do_front_office",   "BOOLEAN DEFAULT 0"),
        ("students", "user_id",               "INTEGER"),
        ("payments", "fee_head",              "VARCHAR"),
    ]
    with engine.connect() as conn:
        for table, col, decl in add_col:
            try:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col} {decl}"))
                conn.commit()
            except Exception:
                pass

        # Backfill teacher_classes join table from legacy classes_taught string
        try:
            conn.execute(text(
                "CREATE TABLE IF NOT EXISTS teacher_classes "
                "(id INTEGER PRIMARY KEY, teacher_id INTEGER NOT NULL, student_class VARCHAR NOT NULL)"
            ))
            conn.commit()
            teachers = conn.execute(text("SELECT id, classes_taught FROM teachers")).fetchall()
            for tid, cls_str in teachers:
                if not cls_str:
                    continue
                existing = conn.execute(
                    text("SELECT 1 FROM teacher_classes WHERE teacher_id=:tid LIMIT 1"),
                    {"tid": tid}
                ).fetchone()
                if existing:
                    continue
                for cls in [c.strip() for c in cls_str.split(",") if c.strip()]:
                    conn.execute(
                        text("INSERT INTO teacher_classes (teacher_id, student_class) VALUES (:tid, :cls)"),
                        {"tid": tid, "cls": cls}
                    )
            conn.commit()
        except Exception:
            pass


DEFAULT_TILES = [
    {"label": "Tuition Fee",   "kind": "payment", "fee_head": "Tuition",
     "icon": "📚", "color": "#d4a574", "sort_order": 10},
    {"label": "Transport Fee", "kind": "payment", "fee_head": "Transport",
     "icon": "🚌", "color": "#a3d977", "sort_order": 20},
    {"label": "Books Fee",     "kind": "payment", "fee_head": "Books",
     "icon": "📖", "color": "#fbbf24", "sort_order": 30},
    {"label": "Uniform Fee",   "kind": "payment", "fee_head": "Uniform",
     "icon": "👕", "color": "#c89bf5", "sort_order": 40},
    {"label": "Other Fee",     "kind": "payment", "fee_head": "Other",
     "icon": "💰", "color": "#7dd3fc", "sort_order": 50},
    {"label": "Salary",        "kind": "expense", "category": "salary",
     "icon": "👨‍🏫", "color": "#f97362", "sort_order": 60},
    {"label": "Utilities",     "kind": "expense", "category": "utilities",
     "icon": "💡", "color": "#fb923c", "sort_order": 70},
    {"label": "Supplies",      "kind": "expense", "category": "supplies",
     "icon": "📦", "color": "#a78bfa", "sort_order": 80},
    {"label": "Maintenance",   "kind": "expense", "category": "maintenance",
     "icon": "🔧", "color": "#94a3b8", "sort_order": 90},
]


MIN_OWNER_PASSWORD_LEN = 12


def _seed_logins(db):
    """Create the first logins.

    Dev and the public demo get the well-known owner123/staff123 accounts.
    A real production deploy (production and not demo mode) never does: the
    first owner comes from INITIAL_OWNER_EMAIL / INITIAL_OWNER_PASSWORD, and
    startup aborts if no owner exists and those aren't set.
    """
    if auth.is_production() and not demo_mode_enabled():
        if db.query(models.User).filter(models.User.role == "owner").first():
            return
        email = (os.getenv("INITIAL_OWNER_EMAIL") or "").strip()
        password = os.getenv("INITIAL_OWNER_PASSWORD") or ""
        if not email or len(password) < MIN_OWNER_PASSWORD_LEN:
            raise RuntimeError(
                "No owner account exists. Set INITIAL_OWNER_EMAIL and "
                f"INITIAL_OWNER_PASSWORD (>= {MIN_OWNER_PASSWORD_LEN} chars) for the "
                "first start, or DEMO_MODE=true for a public demo.")
        db.add(models.User(name="School Owner", email=email,
                           password=auth.hash_password(password),
                           role="owner", status="active"))
        return

    if not db.query(models.User).filter(models.User.email == "owner@sage.school").first():
        db.add(models.User(
            name="School Owner", email="owner@sage.school",
            password=auth.hash_password("owner123"),
            role="owner", status="active",
        ))
    if not db.query(models.User).filter(models.User.email == "staff@sage.school").first():
        db.add(models.User(
            name="Front Office", email="staff@sage.school",
            password=auth.hash_password("staff123"),
            role="staff", status="active",
        ))


def seed_defaults():
    db = SessionLocal()
    try:
        _seed_logins(db)
        for acct_name in ("cash", "bank"):
            if not db.query(models.Account).filter(models.Account.name == acct_name).first():
                db.add(models.Account(name=acct_name, opening_balance=0))
        if db.query(models.Tile).count() == 0:
            for t in DEFAULT_TILES:
                db.add(models.Tile(**t))
        db.commit()
    finally:
        db.close()


_scanner_task = None


def _maybe_seed_demo():
    """Populate demo data when SEED_DEMO is truthy (idempotent)."""
    if os.getenv("SEED_DEMO", "").lower() not in ("1", "true", "yes"):
        return
    if auth.is_production() and not demo_mode_enabled():
        # Seeding publishes well-known passwords; only allowed on a demo instance.
        print("[demo_seed] skipped: SEED_DEMO needs DEMO_MODE in production")
        return
    import demo_seed
    db = SessionLocal()
    try:
        if demo_seed.seed_demo(db):
            print("[demo_seed] demo data seeded")
    except Exception as e:
        print(f"[demo_seed] failed: {e}")
    finally:
        db.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _scanner_task
    _migrate()
    seed_defaults()
    _maybe_seed_demo()
    _scanner_task = asyncio.create_task(scanner_agent.scheduler_loop())
    yield
    if _scanner_task:
        _scanner_task.cancel()


app = FastAPI(
    title="Sage — AI-first School ERP",
    description="AI-powered school management for K-10.",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(AuditMiddleware)


@app.middleware("http")
async def no_store_api(request, call_next):
    """Stop browsers caching API responses, so freshly added/edited data shows
    immediately after a save instead of only after a hard reload."""
    response = await call_next(request)
    if request.url.path.startswith("/api"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
        response.headers["Pragma"] = "no-cache"
    return response


# CORS origins are env-driven for deploy. ALLOWED_ORIGINS is a comma-separated
# list of frontend URLs; defaults to local dev.
_default_origins = "http://localhost:3000,http://127.0.0.1:3000"
ALLOWED_ORIGINS = [
    o.strip() for o in os.getenv("ALLOWED_ORIGINS", _default_origins).split(",") if o.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount every agent. Each owns one job:
#   auth         — sign in, sign up, password reset, user admin
#   students     — student records + roster + CSV import/export
#   fees         — fee structures + bills + payments + receipts
#   finance      — live cash + bank balances
#   expenses     — categorized school expenses
#   reports      — dashboard, daily/monthly/yearly summaries
#   tiles        — front-office quick-action tiles
#   exams        — exams + marks + per-student performance
#   teachers     — teacher records (Owner CRUD)
#   assignments  — assignments per class/subject (Teacher CRUD)
#   teacher_self — /teacher/me dashboard + view of own classes
#   student_self — /student/me dashboard + own marks/assignments
#   audit        — read-only view of the audit log
#   scanner      — nightly self-check + on-demand run
#   ai           — Owner-only assistant; proposes actions, never auto-applies
# Every agent is mounted under /api so a single service can also serve the React
# app at / without route collisions (e.g. the SPA's /students vs the API's).
for r in (auth_agent.router, students_agent.router, fees_agent.router,
          finance_agent.router, expenses_agent.router, reports_agent.router,
          tiles_agent.router, exams_agent.router, teachers_agent.router,
          assignments_agent.router, teacher_self_agent.router,
          student_self_agent.router, audit_agent.router, scanner_agent.router,
          ai_agent.router, records_agent.router, insights_agent.router,
          attendance_agent.router, timetable_agent.router,
          parents_agent.router, announcements_agent.router, config_agent.router):
    app.include_router(r, prefix="/api")


@app.get("/healthz")
def health():
    return {
        "name": "Sage",
        "tagline": "AI-powered School ERP",
        "version": "1.0.0",
        "status": "ok",
    }


# ---- Single-service mode: serve the built React app from / ----
# When FRONTEND_BUILD_DIR points at a CRA build, FastAPI serves the SPA and its
# assets here; the API stays under /api. In two-service mode the dir is absent
# and / falls back to the health JSON.
FRONTEND_BUILD_DIR = os.getenv(
    "FRONTEND_BUILD_DIR",
    os.path.join(os.path.dirname(__file__), "..", "frontend", "build"),
)

if os.path.isdir(FRONTEND_BUILD_DIR):
    _static = os.path.join(FRONTEND_BUILD_DIR, "static")
    if os.path.isdir(_static):
        app.mount("/static", StaticFiles(directory=_static), name="static")

    _index = os.path.join(FRONTEND_BUILD_DIR, "index.html")

    # index.html + the service worker must always be revalidated so app and SW
    # updates (like cache-strategy changes) reach users without a hard refresh.
    _no_cache = {"Cache-Control": "no-cache, must-revalidate"}

    @app.get("/{full_path:path}")
    def spa(full_path: str):
        # Never let the SPA swallow API calls.
        if full_path.startswith("api/"):
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        candidate = os.path.join(FRONTEND_BUILD_DIR, full_path)
        if full_path and os.path.isfile(candidate):
            headers = _no_cache if full_path == "service-worker.js" else None
            return FileResponse(candidate, headers=headers)
        return FileResponse(_index, headers=_no_cache)
else:
    @app.get("/")
    def root():
        return {"name": "Sage", "status": "ok",
                "note": "API is under /api; set FRONTEND_BUILD_DIR to serve the SPA here."}
