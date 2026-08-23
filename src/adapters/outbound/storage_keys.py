"""Shared artifact key validation for tenant-scoped object storage."""

from __future__ import annotations

from domain.exceptions.errors import ValidationError


def tenant_run_artifact_key(relative_path: str) -> str:
    """Require tenant_id/run_id/artifact_id object keys without path escape."""
    cleaned = relative_path.replace("\\", "/").lstrip("/")
    parts = [part for part in cleaned.split("/") if part]
    if not parts or ".." in parts:
        raise ValidationError("artifact path must remain below artifact root")
    if len(parts) < 3:
        raise ValidationError(
            "artifact key must be tenant_id/run_id/artifact_id",
        )
    return "/".join(parts)


def tenant_run_prefix(tenant_id: str, run_id: str) -> str:
    """Return a two-segment tenant/run prefix used for retention deletes."""
    if not tenant_id.strip() or not run_id.strip():
        raise ValidationError("tenant_id and run_id must not be empty")
    if ".." in tenant_id or ".." in run_id or "/" in tenant_id or "/" in run_id:
        raise ValidationError("artifact path must remain below artifact root")
    return f"{tenant_id}/{run_id}"
