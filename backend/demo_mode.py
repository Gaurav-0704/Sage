"""Public-demo guard.

The hosted demo publishes the seeded owner credentials so anyone can explore.
In demo mode, actions that would lock other visitors out or wipe the instance
are refused server-side:

- changing a password or the signed-in account's email/name (/auth/me*)
- password reset via emailed code (/auth/reset)
- deleting user accounts
- the "clear all school data" endpoint (/config/reset-data), which is also
  refused on any production deploy: it is a local-development convenience only

DEMO_MODE=true|false controls it. When DEMO_MODE is unset it follows SEED_DEMO,
so a seeded (public-credential) instance is protected by default.
"""

import os

from fastapi import HTTPException

_TRUTHY = ("1", "true", "yes", "on")

DEMO_BLOCKED_DETAIL = "Disabled in the public demo so every visitor gets a working instance."


def demo_mode_enabled() -> bool:
    """Read at call time so the flag can change without re-importing modules."""
    raw = os.getenv("DEMO_MODE")
    if raw is None or raw.strip() == "":
        raw = os.getenv("SEED_DEMO", "")
    return raw.strip().lower() in _TRUTHY


def forbid_in_demo() -> None:
    """FastAPI dependency: 403 when demo mode is on."""
    if demo_mode_enabled():
        raise HTTPException(status_code=403, detail=DEMO_BLOCKED_DETAIL)


def reset_data_allowed() -> bool:
    """The one-click wipe is a local-dev convenience: never in demo or production."""
    import auth  # local import: auth reads env at import time
    return not demo_mode_enabled() and not auth.is_production()


def forbid_reset_data() -> None:
    """FastAPI dependency for /config/reset-data."""
    if demo_mode_enabled():
        raise HTTPException(status_code=403, detail=DEMO_BLOCKED_DETAIL)
    if not reset_data_allowed():
        raise HTTPException(status_code=403,
                            detail="Clearing all data is disabled on production deployments.")
