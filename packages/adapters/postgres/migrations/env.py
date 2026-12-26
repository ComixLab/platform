from __future__ import annotations

import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from packages.adapters.postgres.models import Base

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

env_db_url = os.getenv("COMIXLAB_DATABASE_URL", "").strip()
if env_db_url:
    if env_db_url.startswith("postgresql://"):
        env_db_url = "postgresql+psycopg://" + env_db_url[len("postgresql://") :]
    config.set_main_option("sqlalchemy.url", env_db_url.replace("%", "%%"))

if not config.get_main_option("sqlalchemy.url"):
    raise RuntimeError("Set COMIXLAB_DATABASE_URL before running Alembic migrations.")

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
