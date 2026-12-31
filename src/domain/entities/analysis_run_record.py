"""Persistence mapping for analysis-run aggregates."""

from __future__ import annotations

from datetime import datetime
import re
from typing import Any, Optional

from domain.entities.analysis_run import AnalysisRun
from domain.entities.scan_records import (
    Evidence,
    Finding,
    PageTarget,
    ReportArtifact,
)
from domain.value_objects.enums import (
    AgentKind,
    DeviceProfile,
    EvidenceKind,
    FindingClassification,
    PageEligibilityStatus,
    ReportFormat,
    RunState,
    Severity,
    VerificationStatus,
)
from domain.value_objects.operational import CoverageStats
from domain.value_objects.scan import ScanPreferences, TargetUrl
from domain.value_objects.work_lease import WorkLease


def run_to_record(run: AnalysisRun) -> dict[str, Any]:
    """Serialize a run for persistence."""
    lease = None
    if run.lease is not None:
        lease = {
            "owner_id": run.lease.owner_id,
            "expires_at": run.lease.expires_at.isoformat(),
            "attempt": run.lease.attempt,
            "application_version": run.lease.application_version,
        }
    return {
        "run_id": run.run_id,
        "tenant_id": run.tenant_id,
        "target_url": run.target_url.value,
        "preferences": {
            "max_pages": run.preferences.max_pages,
            "max_depth": run.preferences.max_depth,
            "device_profile": run.preferences.device_profile.value,
            "enabled_agents": sorted(
                agent.value for agent in run.preferences.enabled_agents
            ),
            "check_external_links": run.preferences.check_external_links,
        },
        "state": run.state.value,
        "created_at": run.created_at.isoformat(),
        "updated_at": run.updated_at.isoformat(),
        "pages": [
            {
                **page.__dict__,
                "eligibility_status": page.eligibility_status.value,
            }
            for page in run.pages
        ],
        "findings": [finding_to_record(finding) for finding in run.findings],
        "artifacts": [_artifact_to_record(artifact) for artifact in run.artifacts],
        "summary": run.summary,
        "coverage": run.coverage.__dict__,
        "failure_reason": run.failure_reason,
        "version": run.version,
        "lease": lease,
    }


def run_from_record(payload: dict[str, Any]) -> AnalysisRun:
    """Rebuild a run from persisted data."""
    run = AnalysisRun(
        run_id=payload["run_id"],
        tenant_id=payload["tenant_id"],
        target_url=TargetUrl(payload["target_url"]),
        preferences=ScanPreferences(
            max_pages=payload["preferences"]["max_pages"],
            max_depth=payload["preferences"]["max_depth"],
            device_profile=DeviceProfile(
                payload["preferences"].get("device_profile", "desktop"),
            ),
            enabled_agents=frozenset(
                AgentKind(agent)
                for agent in payload["preferences"].get(
                    "enabled_agents",
                    [agent.value for agent in AgentKind],
                )
            ),
            check_external_links=payload["preferences"].get(
                "check_external_links",
                True,
            ),
        ),
        state=RunState(payload["state"]),
        created_at=parse_iso_datetime(payload["created_at"]),
        updated_at=parse_iso_datetime(
            payload.get("updated_at", payload["created_at"]),
        ),
        version=int(payload.get("version", 1)),
        lease=_lease_from_record(payload.get("lease")),
    )
    run.pages = [
        PageTarget(
            **{
                **page,
                "eligibility_status": PageEligibilityStatus(
                    page.get("eligibility_status", PageEligibilityStatus.ELIGIBLE.value),
                ),
            },
        )
        for page in payload.get("pages", [])
    ]
    run.findings = [
        finding_from_record(finding) for finding in payload.get("findings", [])
    ]
    run.artifacts = [
        _artifact_from_record(artifact) for artifact in payload.get("artifacts", [])
    ]
    run.summary = payload.get("summary", {})
    run.coverage = CoverageStats(**payload.get("coverage", {}))
    run.failure_reason = payload.get("failure_reason")
    return run


def finding_to_record(finding: Finding) -> dict[str, Any]:
    """Serialize one finding for run or batch artifacts."""
    return {
        "finding_id": finding.finding_id,
        "category": finding.category,
        "severity": finding.severity.value,
        "title": finding.title,
        "description": finding.description,
        "fingerprint": finding.fingerprint,
        "confidence": finding.confidence,
        "location": finding.location,
        "classification": finding.classification.value,
        "screenshot_ref": finding.screenshot_ref,
        "reproduction_steps": finding.reproduction_steps,
        "business_impact": finding.business_impact,
        "technical_impact": finding.technical_impact,
        "recommended_fix": finding.recommended_fix,
        "detection_method": finding.detection_method,
        "verification_status": finding.verification_status.value,
        "evidence": [
            {
                **evidence.__dict__,
                "kind": evidence.kind.value,
            }
            for evidence in finding.evidence
        ],
    }


def finding_from_record(finding: dict[str, Any]) -> Finding:
    """Rebuild one finding from persisted JSON."""
    classification_raw = finding.get("classification")
    verification_raw = finding.get("verification_status")
    return Finding(
        finding_id=finding["finding_id"],
        category=finding["category"],
        severity=Severity(finding["severity"]),
        title=finding["title"],
        description=finding["description"],
        fingerprint=finding["fingerprint"],
        confidence=finding["confidence"],
        location=str(finding.get("location", "")),
        classification=FindingClassification(classification_raw)
        if classification_raw
        else FindingClassification.DIRECT_OBSERVATION,
        screenshot_ref=finding.get("screenshot_ref"),
        reproduction_steps=str(finding.get("reproduction_steps", "")),
        business_impact=str(finding.get("business_impact", "")),
        technical_impact=str(finding.get("technical_impact", "")),
        recommended_fix=str(finding.get("recommended_fix", "")),
        detection_method=str(finding.get("detection_method", "")),
        verification_status=VerificationStatus(verification_raw)
        if verification_raw
        else VerificationStatus.NOT_APPLICABLE,
        evidence=[
            Evidence(
                **{
                    **evidence,
                    "kind": EvidenceKind(evidence["kind"]),
                },
            )
            for evidence in finding["evidence"]
        ],
    )


def _artifact_to_record(artifact: ReportArtifact) -> dict[str, Any]:
    """Serialize one report artifact including optional retention."""
    record = {
        **artifact.__dict__,
        "format": artifact.format.value,
    }
    if artifact.retention_until is not None:
        record["retention_until"] = artifact.retention_until.isoformat()
    else:
        record["retention_until"] = None
    return record


def _artifact_from_record(artifact: dict[str, Any]) -> ReportArtifact:
    """Rebuild a report artifact and parse optional retention timestamps."""
    retention_raw = artifact.get("retention_until")
    retention_until = (
        parse_iso_datetime(retention_raw) if retention_raw else None
    )
    return ReportArtifact(
        artifact_id=artifact["artifact_id"],
        run_id=artifact["run_id"],
        format=ReportFormat(artifact["format"]),
        storage_ref=artifact["storage_ref"],
        checksum=artifact["checksum"],
        retention_until=retention_until,
    )


def _lease_from_record(payload: Optional[dict[str, Any]]) -> Optional[WorkLease]:
    """Rebuild a work lease when the persisted payload includes one."""
    if not payload:
        return None
    try:
        return WorkLease(
            owner_id=str(payload["owner_id"]),
            expires_at=parse_iso_datetime(payload["expires_at"]),
            attempt=int(payload["attempt"]),
            application_version=str(payload["application_version"]),
        )
    except (KeyError, TypeError, ValueError):
        return None


def parse_iso_datetime(raw: object) -> datetime:
    """Parse ISO-8601 timestamps including 1–6 fractional-second digits."""
    text = str(raw).strip()
    if text.endswith("Z"):
        text = f"{text[:-1]}+00:00"
    match = re.match(
        r"^(?P<head>\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2})"
        r"(?:\.(?P<frac>\d+))?"
        r"(?P<tz>.*)$",
        text,
    )
    if match is None:
        raise ValueError("invalid ISO timestamp")
    frac = match.group("frac") or "0"
    normalized = f"{match.group('head')}.{(frac + '000000')[:6]}{match.group('tz')}"
    return datetime.fromisoformat(normalized)


def mark_unreadable_run_payload(
    payload: object,
    tenant_id: str,
    run_id: str,
) -> dict[str, Any]:
    """Build a FAILED payload without requiring a fully valid source record."""
    record: dict[str, Any]
    if isinstance(payload, dict):
        record = dict(payload)
    else:
        record = {}
    record["tenant_id"] = str(record.get("tenant_id") or tenant_id)
    record["run_id"] = str(record.get("run_id") or run_id)
    record["state"] = RunState.FAILED.value
    record["failure_reason"] = "run payload unreadable"
    record["lease"] = None
    record["version"] = int(record.get("version") or 1) + 1
    return record
