"""Operational health and metrics routes outside /api/v1."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.responses import JSONResponse, PlainTextResponse, Response

from adapters.outbound.observability.in_memory_metrics import InMemoryMetricsAdapter
from bootstrap.container import Container


def register_operational_routes(app: FastAPI, container: Container) -> None:
    """Register liveness, readiness, and Prometheus metrics endpoints."""

    @app.get("/health/live")
    def live() -> dict[str, str]:
        """Process is alive; no dependency calls."""
        return {"status": "live"}

    @app.get("/health/ready", response_model=None)
    def ready() -> Response:
        """Config is valid and required stores answer ping."""
        try:
            container.repository.ping()
            container.artifact_store.ping()
        except Exception:
            return JSONResponse(status_code=503, content={"status": "not-ready"})
        return JSONResponse(status_code=200, content={"status": "ready"})

    @app.get("/metrics")
    def metrics() -> PlainTextResponse:
        """Return Prometheus-format operational samples."""
        body = ""
        if isinstance(container.metrics, InMemoryMetricsAdapter):
            body = container.metrics.render_prometheus()
        return PlainTextResponse(content=body, media_type="text/plain; version=0.0.4")
