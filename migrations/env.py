"""Alembic entry point, keeping database resources local to each run."""

from logging.config import fileConfig

from alembic import context
from alembic.config import Config
from sqlalchemy import engine_from_config, pool

from deribit_prices.database import Base
from deribit_prices.settings import Settings


def run_offline(configuration: Config) -> None:
    context.configure(
        url=configuration.get_main_option("sqlalchemy.url"),
        target_metadata=Base.metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_online(configuration: Config) -> None:
    engine = engine_from_config(
        configuration.get_section(configuration.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    try:
        with engine.connect() as connection:
            context.configure(
                connection=connection,
                target_metadata=Base.metadata,
                compare_type=True,
            )
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


def run_migrations() -> None:
    configuration = context.config
    if configuration.config_file_name is not None:
        fileConfig(configuration.config_file_name, disable_existing_loggers=False)
    if not configuration.get_main_option("sqlalchemy.url"):
        configuration.set_main_option("sqlalchemy.url", Settings().database_url.replace("%", "%%"))
    if context.is_offline_mode():
        run_offline(configuration)
    else:
        run_online(configuration)


run_migrations()
