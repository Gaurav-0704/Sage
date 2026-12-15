"""
Shared pytest fixtures for Sage backend tests.
Uses an in-memory SQLite database — each test gets a fresh one.
"""

import sys
import os
import tempfile

# Must be set before any app module is imported:
# - SAGE_DATA_DIR: CSV mirrors go to a temp dir, never the tracked data/ files.
# - SECRET_KEY: a fixed, strong test key (no reliance on dev fallbacks).
os.environ.setdefault("SAGE_DATA_DIR", tempfile.mkdtemp(prefix="sage-test-data-"))
os.environ.setdefault("SECRET_KEY", "test-only-secret-key-0123456789abcdef0123")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base
import models
import auth


@pytest.fixture(autouse=True)
def _reset_rate_limits():
    """Rate-limit counters are process-global; isolate every test."""
    import ratelimit
    ratelimit.limiter.reset_all()
    yield
    ratelimit.limiter.reset_all()


@pytest.fixture()
def db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        # One shared connection, so the in-memory DB is the same across threads
        # (FastAPI's TestClient runs sync endpoints in a worker thread).
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    yield session
    session.close()
    Base.metadata.drop_all(bind=engine)


@pytest.fixture()
def owner_user(db):
    u = models.User(
        name="Test Owner", email="owner@test.com",
        password=auth.hash_password("test123"),
        role="owner", status="active",
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


@pytest.fixture()
def student(db):
    s = models.Student(
        admission_no="TEST001", name="Arjun Kumar",
        student_class="5", section="A",
        parent_name="Suresh Kumar", phone="9876543210",
        last_year_dues=0, status="active",
    )
    db.add(s)
    db.commit()
    db.refresh(s)
    return s


@pytest.fixture()
def fee_structure(db):
    fs = models.FeeStructure(
        student_class="5", academic_year="2025-26",
        tuition_fee=12000, transport_fee=3000,
        books_fee=2000, uniform_fee=1500, other_fee=500,
    )
    db.add(fs)
    db.commit()
    db.refresh(fs)
    return fs
