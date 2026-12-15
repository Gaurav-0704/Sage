"""
Security hardening tests.

- SECRET_KEY: no hardcoded fallback; production refuses missing/weak keys.
- Demo mode: the public demo can't be locked or wiped by a visitor.
- Tests never rewrite the tracked data/ CSVs.
"""

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import auth
import demo_mode
import models
import school_constants
from agents import auth_agent, config_agent
from dependencies import get_current_user, get_db, require_owner

PROD_VARS = ("SAGE_ENV", "RAILWAY_ENVIRONMENT", "RAILWAY_ENVIRONMENT_NAME",
             "RAILWAY_PROJECT_ID")


@pytest.fixture()
def clean_env(monkeypatch):
    for v in PROD_VARS + ("SECRET_KEY", "DEMO_MODE", "SEED_DEMO"):
        monkeypatch.delenv(v, raising=False)
    return monkeypatch


class TestSecretKey:
    def test_production_without_key_fails_fast(self, clean_env):
        clean_env.setenv("SAGE_ENV", "production")
        with pytest.raises(RuntimeError):
            auth.load_secret_key()

    @pytest.mark.parametrize("bad", ["change-me-in-production",
                                     "sage-erp-dev-secret-change-in-production",
                                     "short-key"])
    def test_production_rejects_placeholder_or_short(self, clean_env, bad):
        clean_env.setenv("RAILWAY_ENVIRONMENT_NAME", "production")
        clean_env.setenv("SECRET_KEY", bad)
        with pytest.raises(RuntimeError):
            auth.load_secret_key()

    def test_railway_is_treated_as_production(self, clean_env):
        clean_env.setenv("RAILWAY_PROJECT_ID", "abc")
        assert auth.is_production()

    def test_production_accepts_strong_key(self, clean_env):
        clean_env.setenv("SAGE_ENV", "production")
        clean_env.setenv("SECRET_KEY", "x" * 40)
        assert auth.load_secret_key() == "x" * 40

    def test_dev_without_key_is_random_not_hardcoded(self, clean_env):
        a, b = auth.load_secret_key(), auth.load_secret_key()
        assert a != b and len(a) >= 32
        assert a != "sage-erp-dev-secret-change-in-production"


class TestDemoModeFlag:
    def test_off_by_default(self, clean_env):
        assert demo_mode.demo_mode_enabled() is False

    def test_follows_seed_demo_when_unset(self, clean_env):
        clean_env.setenv("SEED_DEMO", "true")
        assert demo_mode.demo_mode_enabled() is True

    def test_explicit_false_overrides_seed_demo(self, clean_env):
        clean_env.setenv("SEED_DEMO", "true")
        clean_env.setenv("DEMO_MODE", "false")
        assert demo_mode.demo_mode_enabled() is False


@pytest.fixture()
def client(db, owner_user):
    app = FastAPI()
    app.include_router(auth_agent.router, prefix="/api")
    app.include_router(config_agent.router, prefix="/api")
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: owner_user
    app.dependency_overrides[require_owner] = lambda: owner_user
    return TestClient(app)


class TestDemoModeEndpoints:
    BLOCKED = [
        ("put", "/api/auth/me/password", {"old_password": "test123", "new_password": "hacked1"}),
        ("put", "/api/auth/me", {"email": "someone@else.com"}),
        ("post", "/api/auth/reset", {"email": "owner@test.com", "code": "000000",
                                     "new_password": "hacked1"}),
        ("delete", "/api/auth/users/999", None),
        ("post", "/api/config/reset-data", None),
    ]

    @pytest.mark.parametrize("method,path,body", BLOCKED)
    def test_blocked_in_demo(self, client, clean_env, method, path, body):
        clean_env.setenv("DEMO_MODE", "true")
        kwargs = {"json": body} if body is not None else {}
        r = getattr(client, method)(path, **kwargs)
        assert r.status_code == 403
        assert r.json()["detail"] == demo_mode.DEMO_BLOCKED_DETAIL

    def test_owner_password_unchanged_after_blocked_attempt(self, client, clean_env, db, owner_user):
        clean_env.setenv("DEMO_MODE", "true")
        client.put("/api/auth/me/password",
                   json={"old_password": "test123", "new_password": "hacked1"})
        db.refresh(owner_user)
        assert auth.verify_password("test123", owner_user.password)

    def test_reset_data_keeps_students_in_demo(self, client, clean_env, db, student):
        clean_env.setenv("DEMO_MODE", "true")
        client.post("/api/config/reset-data")
        assert db.query(models.Student).count() == 1

    def test_password_change_allowed_outside_demo(self, client, clean_env):
        r = client.put("/api/auth/me/password",
                       json={"old_password": "test123", "new_password": "newpass1"})
        assert r.status_code == 200

    def test_config_reports_demo_mode(self, client, clean_env):
        clean_env.setenv("DEMO_MODE", "true")
        assert client.get("/api/config").json()["demo_mode"] is True
        clean_env.setenv("DEMO_MODE", "false")
        assert client.get("/api/config").json()["demo_mode"] is False


def test_tests_never_write_tracked_data_dir():
    repo_data = Path(__file__).resolve().parents[2] / "data"
    assert school_constants.DATA_DIR.resolve() != repo_data.resolve()


class TestFirstOwnerSeeding:
    """Real production deploys never get the well-known owner123 login."""

    def _seed(self, db):
        import main
        main._seed_logins(db)
        db.commit()

    def test_dev_seeds_demo_logins(self, db, clean_env):
        self._seed(db)
        assert db.query(models.User).filter(models.User.email == "owner@sage.school").first()

    def test_production_without_initial_owner_fails(self, db, clean_env):
        clean_env.setenv("SAGE_ENV", "production")
        with pytest.raises(RuntimeError):
            self._seed(db)

    def test_production_rejects_short_initial_password(self, db, clean_env):
        clean_env.setenv("SAGE_ENV", "production")
        clean_env.setenv("INITIAL_OWNER_EMAIL", "head@school.edu")
        clean_env.setenv("INITIAL_OWNER_PASSWORD", "short")
        with pytest.raises(RuntimeError):
            self._seed(db)

    def test_production_seeds_initial_owner_only(self, db, clean_env):
        clean_env.setenv("SAGE_ENV", "production")
        clean_env.setenv("INITIAL_OWNER_EMAIL", "head@school.edu")
        clean_env.setenv("INITIAL_OWNER_PASSWORD", "a-long-passphrase-123")
        self._seed(db)
        emails = {u.email for u in db.query(models.User).all()}
        assert emails == {"head@school.edu"}

    def test_production_with_existing_owner_needs_nothing(self, db, clean_env, owner_user):
        clean_env.setenv("SAGE_ENV", "production")
        self._seed(db)   # no RuntimeError, no extra accounts
        assert db.query(models.User).count() == 1

    def test_demo_in_production_keeps_demo_logins(self, db, clean_env):
        clean_env.setenv("SAGE_ENV", "production")
        clean_env.setenv("DEMO_MODE", "true")
        self._seed(db)
        assert db.query(models.User).filter(models.User.email == "owner@sage.school").first()


def test_public_config_exposes_only_demo_flag(client, clean_env):
    clean_env.setenv("DEMO_MODE", "true")
    assert client.get("/api/config/public").json() == {"demo_mode": True,
                                                        "reset_data_allowed": False}


def test_reset_data_refused_in_production(client, clean_env, db, student):
    clean_env.setenv("SAGE_ENV", "production")
    r = client.post("/api/config/reset-data")
    assert r.status_code == 403
    assert db.query(models.Student).count() == 1


def test_reset_data_works_in_local_dev(client, clean_env, db, student):
    assert client.post("/api/config/reset-data").status_code == 200
    assert db.query(models.Student).count() == 0
