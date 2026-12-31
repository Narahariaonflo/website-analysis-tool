"""Parse structured fields from evidence summary strings without schema change."""

from __future__ import annotations

from typing import Any, Dict


_KNOWN_KEYS = ("source", "target", "status", "class", "method")


def parse_evidence_summary(summary: str) -> Dict[str, Any]:
    """Extract source/target/status/class/method tokens from a summary line."""
    fields: Dict[str, Any] = {}
    # Text from `selector=` on is page markup; its attributes are not fields.
    for part in str(summary or "").split(" selector=", 1)[0].split():
        if "=" not in part:
            continue
        key, value = part.split("=", 1)
        if key not in _KNOWN_KEYS or not value:
            continue
        if key == "status":
            try:
                fields["status_code"] = int(value)
            except ValueError:
                fields["status_code"] = None
            continue
        mapped = {
            "source": "source_url",
            "target": "target_url",
            "class": "classification",
            "method": "probe_method",
        }[key]
        fields[mapped] = value
    return fields


def evidence_row_preview(item: Any) -> Dict[str, Any]:
    """Serialize one evidence row plus parsed link fields when present."""
    parsed = parse_evidence_summary(item.summary)
    return {
        "kind": item.kind.value,
        "page_url": item.page_url,
        "summary": item.summary,
        "artifact_ref": item.artifact_ref,
        "source_url": parsed.get("source_url") or item.page_url,
        "target_url": parsed.get("target_url"),
        "status_code": parsed.get("status_code"),
        "classification": parsed.get("classification"),
        "probe_method": parsed.get("probe_method"),
    }
