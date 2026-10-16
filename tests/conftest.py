"""Shared test fixtures for Billing Service.

All lynteronlib dependencies (auth, database, events, cache) are mocked in
sys.modules *before* any app code is imported, so the suite runs with no real
database, RabbitMQ, or Redis (LYN-12).

Auth strategy mirrors lynteron-messaging-service / lynteron-leads-service:
- ``require_roles`` is bypassed (always resolves to the shared fake user) —
  role-boundary enforcement itself lives in lynteronlib and is not what this
  service needs to regression-lock.
- ``require_school_access`` and ``ensure_student_access`` default to no-op /
  always-allow, but are real callables imported into ``app.api`` by name, so
  individual tests can ``unittest.mock.patch("app.api.require_school_access", ...)``
  / ``patch("app.api.ensure_student_access", ...)`` to assert the route
  actually calls them and actually surfaces the resulting 403 (DEF-2, DEF-7).
"""
import sys
from types import ModuleType
from typing import Annotated, Any
from unittest.mock import MagicMock, AsyncMock
from fastapi import Depends


# ---------------------------------------------------------------------------
# Build a fake authenticated user
# ---------------------------------------------------------------------------
class _FakeUser:
    sub = "user-uuid-123"
    roles = ["OWNER"]
    school_id = 1
    school_ids = [1]
    school_codes = ["SCHOOL001"]
    user_id = 1

    def get(self, k, d=None):
        return getattr(self, k, d)


_FAKE_USER = _FakeUser()


def _fake_current_user_dep():
    return _FAKE_USER


_CurrentUser = Annotated[Any, Depends(_fake_current_user_dep)]

# ---------------------------------------------------------------------------
# Inject stub modules for every lynteronlib path BEFORE any app import
# ---------------------------------------------------------------------------
for mod_path in [
    "lynteronlib", "lynteronlib.auth", "lynteronlib.auth.dependencies",
    "lynteronlib.auth.jwt_handler", "lynteronlib.auth.access_control",
    "lynteronlib.auth.password", "lynteronlib.cache",
    "lynteronlib.database", "lynteronlib.database.session",
    "lynteronlib.events", "lynteronlib.logging", "lynteronlib.health",
    "lynteronlib.middleware", "lynteronlib.metrics", "lynteronlib.schemas",
    "lynteronlib.validators",
]:
    m = ModuleType(mod_path)
    sys.modules[mod_path] = m

sys.modules["lynteronlib.auth.dependencies"].configure_auth = MagicMock()
sys.modules["lynteronlib.auth.dependencies"].require_school_access = MagicMock()

# Service-to-service auth primitives (unused directly by billing-service but
# kept available for parity with other services' stubs).
sys.modules["lynteronlib.auth"].TokenPayload = MagicMock()
sys.modules["lynteronlib.auth"].create_access_token = MagicMock(return_value="svc-token")
sys.modules["lynteronlib.auth"].decode_access_token = MagicMock(
    return_value=MagicMock(exp=None)
)
sys.modules["lynteronlib.auth"].require_roles = MagicMock(
    side_effect=lambda *roles: _fake_current_user_dep
)
sys.modules["lynteronlib.auth"].CurrentUser = _CurrentUser
sys.modules["lynteronlib.auth"].configure_auth = MagicMock()

# require_school_access: real callers pass (current_user, school_id) and get
# None back on success / HTTPException(403) on failure. Default here is a
# no-op MagicMock (always "passes") — DEF-2 regression tests override this
# per-test via `patch("app.api.require_school_access", side_effect=...)`.
sys.modules["lynteronlib.auth"].require_school_access = MagicMock()

# ensure_student_access: default no-op that "finds" the student and lets the
# caller through (returns a truthy context) — DEF-7 regression tests override
# this per-test via `patch("app.api.ensure_student_access", ...)`.
sys.modules["lynteronlib.auth.access_control"].ensure_student_access = AsyncMock(
    return_value=MagicMock()
)

sys.modules["lynteronlib.cache"].CacheService = MagicMock
sys.modules["lynteronlib.database.session"].get_session_factory = MagicMock(return_value=MagicMock())
sys.modules["lynteronlib.database"].get_session_factory = MagicMock(return_value=MagicMock())

from sqlalchemy.orm import DeclarativeBase  # noqa: E402


class MockBase(DeclarativeBase):
    pass


sys.modules["lynteronlib.database"].Base = MockBase

sys.modules["lynteronlib.events"].EventPublisher = MagicMock
sys.modules["lynteronlib.events"].EventConsumer = MagicMock


class MockDomainEvent:
    def __init__(self, **kw):
        for k, v in kw.items():
            setattr(self, k, v)

    def model_dump(self):
        return {k: v for k, v in self.__dict__.items()}


sys.modules["lynteronlib.events"].DomainEvent = MockDomainEvent

sys.modules["lynteronlib.logging"].configure_logging = MagicMock()
sys.modules["lynteronlib.health"].check_db = AsyncMock(return_value={"status": "ok"})
sys.modules["lynteronlib.health"].check_redis = AsyncMock(return_value={"status": "ok"})

from starlette.middleware.base import BaseHTTPMiddleware  # noqa: E402
from starlette.requests import Request  # noqa: E402


class _PassthroughMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        return await call_next(request)


sys.modules["lynteronlib.middleware"].CorrelationIdMiddleware = _PassthroughMiddleware
sys.modules["lynteronlib.middleware"].RequestLoggingMiddleware = _PassthroughMiddleware
sys.modules["lynteronlib.middleware"].register_error_handlers = MagicMock()
sys.modules["lynteronlib.metrics"].MetricsCollector = MagicMock
sys.modules["lynteronlib.metrics"].get_metrics = MagicMock(return_value={})

from pydantic import BaseModel  # noqa: E402


class MockHealthResponse(BaseModel):
    service: str = ""
    version: str = ""
    status: str = "healthy"
    checks: dict = {}


sys.modules["lynteronlib.schemas"].HealthResponse = MockHealthResponse

import pytest  # noqa: E402


@pytest.fixture
def mock_session():
    session = AsyncMock()
    session.execute = AsyncMock()
    session.commit = AsyncMock()
    session.rollback = AsyncMock()
    session.flush = AsyncMock()
    session.refresh = AsyncMock()
    session.add = MagicMock()
    session.get = AsyncMock()
    # DEF-18: record_payment wraps its INSERT in a SAVEPOINT. AsyncSession
    # returns an async-context-manager synchronously, so the mock must too.
    session.begin_nested = MagicMock(return_value=MagicMock())
    return session


@pytest.fixture
def mock_current_user():
    """Return shared fake user; restore original attribute values after each test."""
    orig_roles = list(_FAKE_USER.roles)
    orig_school_ids = list(_FAKE_USER.school_ids)
    orig_school_codes = list(_FAKE_USER.school_codes)
    yield _FAKE_USER
    _FAKE_USER.roles = orig_roles
    _FAKE_USER.school_ids = orig_school_ids
    _FAKE_USER.school_codes = orig_school_codes


@pytest.fixture
def fake_current_user_dep():
    """The bare dependency callable that `require_roles(...)` always resolves
    to. Tests can key `app.dependency_overrides` off this object to simulate
    an auth-layer failure (invalid/expired token, insufficient role) that
    would normally be raised by `get_current_user` / `require_roles` inside
    lynteronlib before the route body ever runs."""
    return _fake_current_user_dep


# LYN-11: app.main imports run_migrations_or_fail from lynteronlib.database
# (the real startup migration runner; unit tests never run migrations).
sys.modules["lynteronlib.database"].run_migrations_or_fail = MagicMock()
