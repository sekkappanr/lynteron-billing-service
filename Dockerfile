# syntax=docker/dockerfile:1.7
#
# Starts from the shared Python base image, which already holds Python 3.12,
# lynteronlib and a pinned version of every package the services use (see
# lynteron-shared-lib/docker/base.Dockerfile). This file only adds the service.
# The base comes in as the "base" build context:
#   docker compose build <service>          (lynteron-edu-platform; supplies it)
#   docker build --build-context base=docker-image://ghcr.io/sekkappanr/lynteron-python-base:latest .
FROM base
WORKDIR /app

COPY pyproject.toml .
# Usually a no-op: everything it needs is already in the base image.
RUN --mount=type=cache,target=/root/.cache/pip pip install .

COPY app /app/app
COPY alembic.ini /app/alembic.ini
COPY migrations /app/migrations

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
