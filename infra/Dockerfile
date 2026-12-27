# Local demonstration image for the API (Phase 14, task 14F).
#
# Synthetic data only. This image is for running the project on a developer
# machine; it is not a production deployment (docs/safety-and-scope.md).
#
# Build context is the repository root (infra/docker-compose.yml sets it).
# Dependencies come from the committed uv.lock (--frozen), so nothing new is
# resolved at build time. uvicorn is declared in the `dev` dependency group, so
# that group is installed too.

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH" \
    PYTHONPATH=/app/backend

RUN pip install --no-cache-dir uv==0.11.29

WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-install-project

COPY backend ./backend

RUN useradd --system --create-home --uid 10001 app \
    && mkdir -p /app/backend/.artifacts \
    && chown -R app /app/backend/.artifacts
USER app

WORKDIR /app/backend
EXPOSE 8000

# Applies migrations to the database in DATABASE_URL, then serves the API.
# `exec` replaces the shell with uvicorn so it is PID 1 and receives stop signals.
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.api.app:create_app --factory --host 0.0.0.0 --port 8000"]
