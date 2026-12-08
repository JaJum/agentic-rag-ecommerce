# syntax=docker/dockerfile:1
FROM python:3.12-slim AS runtime

ARG INSTALL_AI=false
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY backend/requirements.txt backend/requirements.lock backend/requirements-ai.txt ./backend/
RUN python -m pip install --upgrade pip \
    && pip install -r backend/requirements.lock \
    && if [ "$INSTALL_AI" = "true" ]; then pip install -r backend/requirements-ai.txt; fi

COPY alembic.ini ./
COPY backend ./backend
COPY sample_data ./sample_data
COPY backend/docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh

RUN chmod +x /usr/local/bin/docker-entrypoint.sh \
    && useradd --create-home --uid 10001 appuser \
    && mkdir -p /app/backend/data /app/.run \
    && chown -R appuser:appuser /app

USER appuser
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=45s --retries=5 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=3)"

ENTRYPOINT ["/usr/local/bin/docker-entrypoint.sh"]
