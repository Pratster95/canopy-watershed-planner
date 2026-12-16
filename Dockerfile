FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    APP_ENV=local \
    PORT=8080

WORKDIR /app

# Create non-root user for container security best practices.
RUN adduser --disabled-password --gecos "" appuser

COPY pyproject.toml README.md LICENSE ./
COPY canopy_watershed_planner ./canopy_watershed_planner

RUN pip install --upgrade pip && pip install ".[gcp]" && chown -R appuser:appuser /app

USER appuser
EXPOSE 8080

CMD ["adk", "api_server", "--host=0.0.0.0", "--port=8080", "."]
