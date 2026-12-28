"""SQLAlchemy engine factory and DB-error translation shared by the repositories."""

from __future__ import annotations

import functools
from collections.abc import Callable
from typing import Any

from sqlalchemy import Engine, create_engine, func, select
from sqlalchemy.exc import SQLAlchemyError

from packages.core.errors import PersistenceError

# Bound every wait on an unresponsive database so a stalled socket cannot hang a request or probe.
PG_CONNECT_TIMEOUT_S = 5
PG_KEEPALIVE_IDLE_S = 10
PG_KEEPALIVE_INTERVAL_S = 5
PG_KEEPALIVE_COUNT = 3
PG_TCP_USER_TIMEOUT_MS = 15_000
POOL_CHECKOUT_TIMEOUT_S = 10
PING_STATEMENT_TIMEOUT_MS = 3_000


def _pg_engine_options() -> dict[str, Any]:
    return {
        "pool_timeout": POOL_CHECKOUT_TIMEOUT_S,
        "connect_args": {
            "connect_timeout": PG_CONNECT_TIMEOUT_S,
            "keepalives": 1,
            "keepalives_idle": PG_KEEPALIVE_IDLE_S,
            "keepalives_interval": PG_KEEPALIVE_INTERVAL_S,
            "keepalives_count": PG_KEEPALIVE_COUNT,
            "tcp_user_timeout": PG_TCP_USER_TIMEOUT_MS,
        },
    }


def create_db_engine(database_url: str) -> Engine:
    """Create a SQLAlchemy engine with connection liveness checks enabled."""
    clean_url = database_url.strip()
    if not clean_url:
        raise ValueError("COMIXLAB_DATABASE_URL must be set when repository_backend=postgres")
    if clean_url.startswith("postgresql://"):
        clean_url = "postgresql+psycopg://" + clean_url[len("postgresql://") :]
    options = _pg_engine_options() if clean_url.startswith("postgresql") else {}
    return create_engine(clean_url, pool_pre_ping=True, **options)


def translate_db_errors[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    """Re-raise SQLAlchemy failures as the port-level PersistenceError."""

    @functools.wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return func(*args, **kwargs)
        except SQLAlchemyError as exc:
            raise PersistenceError(str(exc)) from exc

    return wrapper


@translate_db_errors
def ping_db(engine: Engine) -> None:
    """Execute a lightweight SELECT 1 probe (no raw SQL) against Postgres."""
    with engine.connect() as conn:
        if (
            conn.dialect.name == "postgresql"
        ):  # server-side cap; socket stalls use the options above
            conn.execute(
                select(func.set_config("statement_timeout", str(PING_STATEMENT_TIMEOUT_MS), True))
            )
        conn.execute(select(1))
