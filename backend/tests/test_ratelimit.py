"""Rate limiting: login/reset brute force, and the demo-mode AI cost cap."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import models
import ratelimit
from agents import ai_agent, auth_agent, insights_agent
from dependencies import get_current_user, get_db, require_owner


@pytest.fixture()
def env(monkeypatch):
    for v in ("SAGE_ENV", "RAILWAY_ENVIRONMENT", "RAILWAY_ENVIRONMENT_NAME",
              "RAILWAY_PROJECT_ID", "DEMO_MODE", "SEED_DEMO", "LOGIN_MAX_FAILURES",
              "LOGIN_WINDOW_SECONDS", "RESET_MAX_FAILURES",
              "AI_DEMO_PER_VISITOR_PER_HOUR", "AI_DEMO_GLOBAL_PER_DAY"):
        monkeypatch.delenv(v, raising=False)
    return monkeypatch


class TestSlidingWindow:
    def test_counts_expire_after_window(self):
        w = ratelimit.SlidingWindow()
        w.add("k", now=0); w.add("k", now=5)
        assert w.count("k", 10, now=9) == 2
        assert w.count("k", 10, now=12) == 1
        assert w.retry_after("k", 10, now=12) == 3
        assert w.count("k", 10, now=20) == 0


@pytest.fixture()
def auth_client(db, owner_user):
    app = FastAPI()
    app.include_router(auth_agent.router, prefix="/api")
    app.dependency_overrides[get_db] = lambda: db
    return TestClient(app)


def _login(c, pw, email="owner@test.com"):
    return c.post("/api/auth/login", json={"email": email, "password": pw})


class TestLoginLimit:
    def test_locks_after_max_failures_even_with_right_password(self, auth_client, env):
        env.setenv("LOGIN_MAX_FAILURES", "3")
        for _ in range(3):
            assert _login(auth_client, "wrong").status_code == 401
        r = _login(auth_client, "test123")
        assert r.status_code == 429
        assert int(r.headers["Retry-After"]) > 0

    def test_success_clears_email_counter(self, auth_client, env):
        env.setenv("LOGIN_MAX_FAILURES", "3")
        _login(auth_client, "wrong"); _login(auth_client, "wrong")
        assert _login(auth_client, "test123").status_code == 200
        # IP counter still holds 2; email counter was cleared
        assert ratelimit.limiter.count("login:email:owner@test.com", 900) == 0

    def test_ip_limit_spans_different_emails(self, auth_client, env):
        env.setenv("LOGIN_MAX_FAILURES", "3")
        for i in range(3):
            _login(auth_client, "x", email=f"user{i}@test.com")
        assert _login(auth_client, "test123").status_code == 429


class TestResetCodeLimit:
    def test_code_guessing_is_capped(self, auth_client, env, db, owner_user):
        env.setenv("RESET_MAX_FAILURES", "3")
        db.add(models.PasswordResetCode(user_id=owner_user.id, code="123456",
                                        expires_at=__import__("datetime").datetime(2999, 1, 1)))
        db.commit()
        body = {"email": "owner@test.com", "new_password": "newpass1"}
        for guess in ("000001", "000002", "000003"):
            assert auth_client.post("/api/auth/reset", json={**body, "code": guess}).status_code == 400
        # even the right code is refused once locked
        assert auth_client.post("/api/auth/reset", json={**body, "code": "123456"}).status_code == 429


@pytest.fixture()
def ai_client(db, owner_user, monkeypatch):
    # Never call Anthropic: stub the endpoint bodies' external work.
    monkeypatch.setattr(insights_agent, "ANTHROPIC_KEY", "test-key")
    monkeypatch.setattr(insights_agent, "generate_insights", lambda db: [])
    app = FastAPI()
    app.include_router(insights_agent.router, prefix="/api")
    app.include_router(ai_agent.router, prefix="/api")
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: owner_user
    app.dependency_overrides[require_owner] = lambda: owner_user
    return TestClient(app)


def _gen(c, ip="1.1.1.1"):
    return c.post("/api/insights/generate", headers={"x-forwarded-for": ip})


class TestAIDemoQuota:
    def test_no_cap_outside_demo(self, ai_client, env):
        env.setenv("AI_DEMO_PER_VISITOR_PER_HOUR", "1")
        assert all(_gen(ai_client).status_code == 200 for _ in range(3))

    def test_per_visitor_hourly_cap(self, ai_client, env):
        env.setenv("DEMO_MODE", "true")
        env.setenv("AI_DEMO_PER_VISITOR_PER_HOUR", "2")
        assert _gen(ai_client).status_code == 200
        assert _gen(ai_client).status_code == 200
        r = _gen(ai_client)
        assert r.status_code == 429 and "hourly" in r.json()["detail"]

    def test_global_daily_cap(self, ai_client, env):
        env.setenv("DEMO_MODE", "true")
        env.setenv("SAGE_ENV", "production")      # trust X-Forwarded-For
        env.setenv("SECRET_KEY", "k" * 40)
        env.setenv("AI_DEMO_GLOBAL_PER_DAY", "3")
        for i in range(3):
            assert _gen(ai_client, ip=f"10.0.0.{i}").status_code == 200
        r = _gen(ai_client, ip="10.0.0.99")
        assert r.status_code == 429 and "today" in r.json()["detail"]

    def test_refused_call_spends_no_quota(self, ai_client, env):
        env.setenv("DEMO_MODE", "true")
        env.setenv("AI_DEMO_PER_VISITOR_PER_HOUR", "1")
        _gen(ai_client); _gen(ai_client); _gen(ai_client)
        assert ratelimit.limiter.count("ai:global", 86400) == 1

    def test_chat_and_stream_are_capped_too(self, ai_client, env):
        env.setenv("DEMO_MODE", "true")
        env.setenv("AI_DEMO_PER_VISITOR_PER_HOUR", "0")
        for path in ("/api/ai/chat", "/api/ai/stream"):
            assert ai_client.post(path, json={"message": "hi"}).status_code == 429


class TestClientIP:
    def _req(self, xff=None, host="9.9.9.9"):
        from starlette.requests import Request
        headers = [(b"x-forwarded-for", xff.encode())] if xff else []
        return Request({"type": "http", "headers": headers, "client": (host, 1)})

    def test_dev_ignores_forwarded_header(self, env):
        assert ratelimit.client_ip(self._req("6.6.6.6")) == "9.9.9.9"

    def test_production_uses_rightmost_forwarded_entry(self, env):
        env.setenv("SAGE_ENV", "production")
        assert ratelimit.client_ip(self._req("6.6.6.6, 203.0.113.7")) == "203.0.113.7"
