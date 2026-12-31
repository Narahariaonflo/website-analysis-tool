"""Deployment manifest policy validation."""

from __future__ import annotations

from pathlib import Path


def test_kubernetes_manifests_isolate_units_and_deny_private_egress() -> None:
    """Checked-in manifests must encode DOC-14 isolation and egress rules."""
    manifest = (
        Path(__file__).resolve().parents[3]
        / "deploy"
        / "kubernetes"
        / "orca.yaml"
    ).read_text(encoding="utf-8")

    for unit in (
        "orca-api",
        "orca-dispatcher",
        "orca-scan-worker",
        "orca-migration",
        "orca-retention",
    ):
        assert f"name: {unit}" in manifest
        assert f"serviceAccountName: {unit}" in manifest or unit == "orca-api"
    assert "serviceAccountName: orca-api" in manifest
    assert "runAsNonRoot: true" in manifest
    assert "readOnlyRootFilesystem: true" in manifest
    assert "automountServiceAccountToken: false" in manifest
    assert "python\", \"-m\", \"adapters.inbound.runtime\", \"api\"" in manifest
    assert "python\", \"-m\", \"adapters.inbound.runtime\", \"dispatcher\"" in manifest
    assert "python\", \"-m\", \"adapters.inbound.runtime\", \"worker\"" in manifest
    assert "python\", \"-m\", \"adapters.inbound.runtime\", \"migrate\"" in manifest
    assert "python\", \"-m\", \"adapters.inbound.runtime\", \"retention\"" in manifest
    assert "/health/live" in manifest
    assert "/health/ready" in manifest
    assert "169.254.0.0/16" in manifest
    assert "10.0.0.0/8" in manifest
    assert "policyTypes:" in manifest
    dockerfile = (
        Path(__file__).resolve().parents[3] / "Dockerfile"
    ).read_text(encoding="utf-8")
    assert "USER 10001" in dockerfile
    assert 'CMD ["python", "-m", "adapters.inbound.runtime", "api"]' in dockerfile
    assert ".[production,browser]" in dockerfile
    assert "playwright install chromium" in dockerfile
    assert "PLAYWRIGHT_BROWSERS_PATH=/ms-playwright" in dockerfile


def test_compose_uses_internal_service_endpoints() -> None:
    """In-container units must reach Postgres and MinIO by Docker DNS."""
    compose = (
        Path(__file__).resolve().parents[3] / "docker-compose.yml"
    ).read_text(encoding="utf-8")
    assert compose.count("\nservices:") == 1
    assert "@postgres:5432/" in compose
    assert "S3_ENDPOINT_URL: http://minio:9000" in compose
    assert 'command: ["python", "-m", "adapters.inbound.runtime", "api", "--reload"]' in compose
    assert '"--poll-seconds"' in compose
    assert "/health/live" in compose
    assert "BROWSER_LAUNCH_ARGS" in compose
    assert "shm_size" in compose
    assert "http://localhost:9000" not in compose
    assert "@localhost:5432" not in compose


def test_compose_dispatcher_runs_under_an_init_reaper() -> None:
    """Orphaned Chromium children must be reaped, not left to Python as PID 1."""
    compose = (
        Path(__file__).resolve().parents[3] / "docker-compose.yml"
    ).read_text(encoding="utf-8")
    dispatcher = compose.split("\n  dispatcher:\n", 1)[1].split("\nvolumes:", 1)[0]
    assert "\n    init: true\n" in dispatcher
