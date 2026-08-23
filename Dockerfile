# OCI image for ORCA API, dispatcher, worker, retention, and migration units.
# Scan units require Chromium: install Playwright browsers before dropping root.

FROM python:3.9-slim

WORKDIR /app
ENV PYTHONPATH=/app/src
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

COPY pyproject.toml /app/pyproject.toml
COPY src /app/src
COPY config /app/config

RUN pip install --no-cache-dir ".[production,browser]" \
    && playwright install-deps chromium \
    && playwright install chromium \
    && useradd --create-home --uid 10001 --shell /usr/sbin/nologin orca \
    && chown -R 10001:10001 /ms-playwright

USER 10001
EXPOSE 8000

CMD ["python", "-m", "adapters.inbound.runtime", "api"]
