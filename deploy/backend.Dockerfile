ARG PYTHON_IMAGE=python:3.12-slim-bookworm
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.14.0
FROM ${UV_IMAGE} AS uv
FROM ${PYTHON_IMAGE} AS packages
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /srv/skillpath/backend
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --locked --no-dev --no-install-project --no-python-downloads --no-cache

FROM ${PYTHON_IMAGE}
ENV PATH="/srv/skillpath/backend/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv/skillpath/backend
COPY --from=packages /srv/skillpath/backend/.venv ./.venv
COPY backend/app ./app
COPY backend/migrations ./migrations
COPY backend/alembic.ini deploy/production.py ./
COPY data/seed/python /srv/skillpath/data/seed/python
COPY data/seed/python-v1 /srv/skillpath/data/seed/python-v1
USER 10001:10001
