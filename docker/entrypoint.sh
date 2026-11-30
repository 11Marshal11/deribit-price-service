#!/bin/sh
set -eu

# Compose waits for PostgreSQL health before starting this container.
alembic upgrade head
exec "$@"
