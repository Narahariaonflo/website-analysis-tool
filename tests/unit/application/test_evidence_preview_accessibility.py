"""Evidence summary parsing when accessibility snippets include HTML attributes."""

from application.reporting.evidence_preview import parse_evidence_summary


def test_selector_snippet_does_not_pollute_parsed_fields() -> None:
    """Attributes in selector= snippets must not overwrite target_url."""
    summary = (
        "rule=image-alt impact=critical "
        "selector=img snippet=<img class=\"hero\" target=\"_blank\"> detail=Fix alt"
    )
    parsed = parse_evidence_summary(summary)
    assert parsed.get("classification") is None
    assert parsed.get("target_url") is None