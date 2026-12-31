"""Normalize, deduplicate, and rank agent findings."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from typing import Dict, List, Sequence, Tuple

from application.agents.contracts import AgentResult
from domain.entities.analysis_run import Finding
from domain.exceptions.errors import ValidationError
from domain.value_objects.enums import Severity


_SEVERITY_RANK = {
    Severity.CRITICAL: 0,
    Severity.HIGH: 1,
    Severity.MEDIUM: 2,
    Severity.LOW: 3,
    Severity.INFO: 4,
}


@dataclass(frozen=True)
class AggregationResult:
    """Deduplicated findings plus agent-scoped limitations."""

    findings: Tuple[Finding, ...]
    limitations: Tuple[str, ...]
    agent_failures: Tuple[str, ...]
    affected_urls: Dict[str, Tuple[str, ...]]


class FindingAggregationService:
    """Apply authoritative domain ranking and fingerprint deduplication."""

    def aggregate(self, results: Sequence[AgentResult]) -> AggregationResult:
        """Merge agent outputs into a ranked, evidence-backed finding set."""
        merged: "OrderedDict[str, Finding]" = OrderedDict()
        urls_by_fingerprint: Dict[str, List[str]] = {}
        limitations: List[str] = []
        failures: List[str] = []

        for result in results:
            limitations.extend(result.warnings)
            if result.failure is not None:
                failures.append(
                    f"{result.agent_name.value}:{result.page_url}:{result.failure.code}",
                )
            for finding in result.findings:
                if not finding.evidence:
                    raise ValidationError("evidence-free findings cannot be aggregated")
                key = finding.fingerprint
                urls_by_fingerprint.setdefault(key, [])
                if key not in merged:
                    merged[key] = finding
                else:
                    existing = merged[key]
                    known = {
                        (item.page_url, item.summary) for item in existing.evidence
                    }
                    extra = [
                        item
                        for item in finding.evidence
                        if (item.page_url, item.summary) not in known
                    ]
                    if extra:
                        merged[key] = Finding(
                            finding_id=existing.finding_id,
                            category=existing.category,
                            severity=existing.severity,
                            title=existing.title,
                            description=existing.description,
                            fingerprint=existing.fingerprint,
                            evidence=list(existing.evidence) + extra,
                            confidence=existing.confidence,
                            location=existing.location,
                        )
                for item in finding.evidence:
                    if item.page_url not in urls_by_fingerprint[key]:
                        urls_by_fingerprint[key].append(item.page_url)

        ranked = sorted(
            merged.values(),
            key=lambda item: (
                _SEVERITY_RANK[item.severity],
                item.category,
                item.title,
                item.fingerprint,
            ),
        )
        return AggregationResult(
            findings=tuple(ranked),
            limitations=tuple(sorted(set(limitations))),
            agent_failures=tuple(sorted(set(failures))),
            affected_urls={
                key: tuple(urls_by_fingerprint[key]) for key in urls_by_fingerprint
            },
        )


_SITE_WIDE_FRACTION = 0.5
_RECURRING_MIN = 2


def classify_finding_scopes(
    affected_urls: Dict[str, Tuple[str, ...]],
    pages_scanned: int,
) -> Dict[str, Dict[str, object]]:
    """Label each fingerprint as page, recurring, or site_wide."""
    scopes: Dict[str, Dict[str, object]] = {}
    scanned = max(int(pages_scanned), 0)
    for fingerprint, urls in affected_urls.items():
        count = len(urls)
        if count < _RECURRING_MIN:
            scope = "page"
        elif scanned > 0 and (count / scanned) >= _SITE_WIDE_FRACTION:
            scope = "site_wide"
        else:
            scope = "recurring"
        scopes[fingerprint] = {
            "scope": scope,
            "occurrence_count": count,
            "affected_urls": list(urls),
        }
    return scopes
