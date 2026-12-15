"""Time helpers.

The schema stores naive UTC datetimes. `datetime.utcnow()` is deprecated in
Python 3.12+, so use `utcnow()` here: same value, no deprecation.
"""

from datetime import datetime, timezone


def utcnow() -> datetime:
    """Current UTC time as a naive datetime (matches the DB columns)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)
