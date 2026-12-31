"""Redaction and serialization for persisted accessibility artifacts."""

from application.evidence.accessibility_evidence import audit_to_json, mask_audit
from application.security.sensitive_data_masker import SensitiveDataMasker
from ports.outbound.results import AccessibilityAuditResult, AccessibilityViolation


def test_mask_audit_redacts_value_attributes() -> None:
    """Form values in HTML snippets must not reach the artifact store."""
    audit = AccessibilityAuditResult(
        page_url="https://example.com/",
        violations=(
            AccessibilityViolation(
                rule_id="label",
                impact="critical",
                target="input",
                summary="Form elements must have labels",
                html='<input value="csrf-token-abc">',
            ),
        ),
    )
    masked = mask_audit(audit, SensitiveDataMasker(()))
    assert '[redacted]"' in masked.violations[0].html
    assert "csrf-token" not in masked.violations[0].html


def test_audit_to_json_omits_artifact_ref() -> None:
    """The stored JSON records scan metadata, not the filesystem path."""
    audit = AccessibilityAuditResult(
        page_url="https://example.com/",
        engine_version="4.14.1",
        artifact_ref="/data/accessibility.json",
    )
    payload = audit_to_json(audit)
    assert '"engine_version":"4.14.1"' in payload
    assert "artifact_ref" not in payload