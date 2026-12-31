"""Mask and serialize an accessibility audit before it is persisted."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, replace

from application.security.sensitive_data_masker import SensitiveDataMasker
from ports.outbound.results import AccessibilityAuditResult


# Form values can hold session or CSRF tokens; a report needs the element, not them.
_VALUE_ATTRIBUTE = re.compile(
    r"""(\bvalue\s*=\s*)("[^"]*"|'[^']*'|[^\s>\]]+)""",
    re.IGNORECASE,
)


def mask_audit(
    audit: AccessibilityAuditResult,
    masker: SensitiveDataMasker,
) -> AccessibilityAuditResult:
    """Redact page-controlled text in selectors, snippets, and details."""

    def _clean(text: str) -> str:
        return masker.mask_text(_VALUE_ATTRIBUTE.sub(r'\1"[redacted]"', text))

    return replace(
        audit,
        violations=tuple(
            replace(
                item,
                target=_clean(item.target),
                html=_clean(item.html),
                detail=_clean(item.detail),
            )
            for item in audit.violations
        ),
    )


def audit_to_json(audit: AccessibilityAuditResult) -> str:
    """Record the engine version, the rules it evaluated, and what it flagged."""
    payload = asdict(audit)
    payload.pop("artifact_ref")
    return json.dumps(payload, separators=(",", ":"))
