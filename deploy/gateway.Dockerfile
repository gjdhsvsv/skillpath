ARG NODE_IMAGE=node:24.16.0-bookworm-slim
ARG NGINX_IMAGE=nginx:1.28-alpine
ARG PYTHON_IMAGE=python:3.12-slim-bookworm
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.14.0
FROM ${UV_IMAGE} AS uv
FROM ${PYTHON_IMAGE} AS exercises
WORKDIR /srv/skillpath/backend
COPY --from=uv /uv /usr/local/bin/uv
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --locked --no-dev --no-install-project --no-python-downloads --no-cache
COPY backend/app/__init__.py backend/app/config.py backend/app/exercises.py ./app/
RUN .venv/bin/python -c "from app.exercises import build_exercises; build_exercises()"

FROM ${NODE_IMAGE} AS frontend
WORKDIR /src
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/index.html frontend/vite.config.ts frontend/tsconfig.json ./
COPY frontend/public ./public
COPY frontend/src ./src
COPY --from=exercises /srv/skillpath/frontend/public/exercises ./public/exercises
RUN npm run build

FROM ${NGINX_IMAGE}
RUN command -v curl >/dev/null || apk add --no-cache curl
COPY --from=frontend /src/dist/ /srv/skillpath/site/
COPY deploy/nginx.conf /etc/nginx/nginx.conf
USER 10001:10001
ENTRYPOINT ["nginx", "-g", "daemon off;"]
