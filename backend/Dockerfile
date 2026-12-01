# syntax=docker/dockerfile:1
FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/venv
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
WORKDIR /app/backend
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY backend/ ./
COPY config/ /app/config/
RUN uv sync --frozen --no-dev && useradd --system --uid 10001 nexus && chown -R nexus /app
USER nexus
ENV PATH="/opt/venv/bin:$PATH" NEXUS_CALENDAR_DIR=/app/config/calendar NEXUS_FRED_SERIES_FILE=/app/config/macro/fred_series.yaml NEXUS_CHARGES_DIR=/app/config/charges TZ=UTC
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]

FROM base AS dev
USER root
RUN uv sync --frozen
USER nexus
