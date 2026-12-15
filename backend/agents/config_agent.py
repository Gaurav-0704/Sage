"""
Config Agent — editable app settings + integration status.

The owner can edit the school profile (name/address/phone/academic year) from
the Settings page; these are stored in the `settings` table and used on receipts
and report cards. Secrets (API keys, SMTP/Razorpay) stay in environment
variables — this agent only *reports whether they're configured*, never their
values, and tells the owner which env var to set.
"""

import os

from fastapi import APIRouter, Depends

from demo_mode import demo_mode_enabled, forbid_reset_data, reset_data_allowed
from sqlalchemy.orm import Session

import models
import schemas
from dependencies import get_db, require_owner, require_school_member

router = APIRouter(prefix="/config", tags=["config"])

PROFILE_KEYS = ("school_name", "school_address", "school_phone", "academic_year")
PROFILE_DEFAULTS = {
    "school_name": "Sage Public School",
    "school_address": "123 Education Lane, Knowledge City",
    "school_phone": "+91 99999 00000",
    "academic_year": "2025-26",
}


def get_setting(db: Session, key: str, default: str = "") -> str:
    row = db.query(models.Setting).filter(models.Setting.key == key).first()
    if row and row.value is not None:
        return row.value
    return PROFILE_DEFAULTS.get(key, default)


def _profile(db: Session) -> dict:
    return {k: get_setting(db, k) for k in PROFILE_KEYS}


def _integration_status() -> dict:
    return {
        "ai":       {"configured": bool(os.getenv("ANTHROPIC_API_KEY")), "env": "ANTHROPIC_API_KEY"},
        "email":    {"configured": bool(os.getenv("RESEND_API_KEY") or os.getenv("SMTP_HOST")),
                     "env": "RESEND_API_KEY or SMTP_HOST/SMTP_USER/SMTP_PASS"},
        "payments": {"configured": bool(os.getenv("RAZORPAY_KEY_ID") and os.getenv("RAZORPAY_KEY_SECRET")),
                     "env": "RAZORPAY_KEY_ID + RAZORPAY_KEY_SECRET"},
    }


@router.get("/public")
def public_config():
    """Unauthenticated: only UI flags (show demo logins? offer the dev-only data wipe?)."""
    return {"demo_mode": demo_mode_enabled(), "reset_data_allowed": reset_data_allowed()}


@router.get("", response_model=schemas.ConfigOut)
def get_config(db: Session = Depends(get_db),
               _user: models.User = Depends(require_school_member)):
    """School profile + which integrations are configured (no secret values)."""
    return schemas.ConfigOut(profile=_profile(db), integrations=_integration_status(),
                             demo_mode=demo_mode_enabled())


@router.put("/profile", response_model=schemas.ConfigOut)
def update_profile(payload: schemas.SchoolProfileIn,
                   db: Session = Depends(get_db),
                   _owner: models.User = Depends(require_owner)):
    """Owner edits the school profile. Only known keys are written."""
    data = payload.model_dump(exclude_unset=True)
    for k in PROFILE_KEYS:
        if k in data and data[k] is not None:
            row = db.query(models.Setting).filter(models.Setting.key == k).first()
            if row:
                row.value = data[k]
            else:
                db.add(models.Setting(key=k, value=data[k]))
    db.commit()
    return schemas.ConfigOut(profile=_profile(db), integrations=_integration_status(),
                             demo_mode=demo_mode_enabled())


def clear_school_data(db: Session) -> dict:
    """Delete all operational data, leaving the empty system intact.

    Removes students, teachers, parents (and their logins) plus everything that
    depends on them — fees, payments, exams, marks, attendance, timetable,
    assignments, submissions, announcements, insights, notifications, audit.
    Keeps: the owner/staff logins, cash/bank accounts, quick-tiles and settings.
    Deleted in FK-safe order (children first). Caller-facing counts returned.
    """
    counts = {}

    def wipe(model, label, flt=None):
        q = db.query(model)
        if flt is not None:
            q = q.filter(flt)
        counts[label] = q.count()
        q.delete(synchronize_session=False)

    # 1) rows that reference students / exams / assignments
    wipe(models.Attendance, "attendance")
    wipe(models.Mark, "marks")
    wipe(models.AssignmentSubmission, "submissions")
    wipe(models.TimetableEntry, "timetable")
    wipe(models.ParentLink, "parent_links")
    wipe(models.Payment, "payments")
    wipe(models.Fee, "fees")
    # 2) their parents
    wipe(models.Assignment, "assignments")
    wipe(models.Exam, "exams")
    wipe(models.FeeStructure, "fee_structures")
    # 3) standalone operational data
    wipe(models.Announcement, "announcements")
    wipe(models.AIInsight, "insights")
    wipe(models.Notification, "notifications")
    wipe(models.ScannerRun, "scanner_runs")
    # 4) rows referencing users (must go before deleting users on Postgres)
    wipe(models.AuditLog, "audit_logs")
    wipe(models.PasswordResetCode, "reset_codes")
    # 5) the records + their logins (keep owner + staff)
    wipe(models.Student, "students")
    wipe(models.Teacher, "teachers")
    wipe(models.User, "users", models.User.role.in_(("teacher", "student", "parent")))

    db.commit()

    # Rewrite the exported sheets to reflect the now-empty database (best effort).
    try:
        from csv_sync import sync_students, sync_records, sync_teachers
        sync_students(db); sync_records(db); sync_teachers(db)
    except Exception:
        pass

    return {k: v for k, v in counts.items() if v}


@router.post("/reset-data", dependencies=[Depends(forbid_reset_data)])
def reset_data(db: Session = Depends(get_db),
               _owner: models.User = Depends(require_owner)):
    """DANGER: wipe all school data, keeping the empty system + owner/staff logins."""
    deleted = clear_school_data(db)
    return {"ok": True, "deleted": deleted}
