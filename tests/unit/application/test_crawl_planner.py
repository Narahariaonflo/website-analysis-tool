"""Unit tests for deterministic bounded crawl planning."""

from __future__ import annotations

from application.orchestration.candidate_url_sanitizer import CandidateUrlSanitizer
from application.orchestration.crawl_planner import CrawlPlannerService
from domain.value_objects.operational import PolicyDecision
from domain.value_objects.scan import ScanPreferences
from ports.outbound.results import DiscoveredLink


class PathPolicy:
    """Allow targets except a deterministic denied path."""

    def evaluate(self, target_url: str) -> PolicyDecision:
        """Return a structured path-policy decision."""
        allowed = "/private" not in target_url
        return PolicyDecision(
            allowed=allowed,
            code="TARGET_ALLOWED" if allowed else "PATH_DENIED",
        )


def make_planner(max_discovered_urls: int = 20) -> CrawlPlannerService:
    """Build a planner with explicit test guardrails."""
    return CrawlPlannerService(
        target_policy=PathPolicy(),
        max_discovered_urls=max_discovered_urls,
        denied_path_prefixes=frozenset({"/admin", "/logout"}),
        tracking_query_parameters=frozenset({"utm_source", "gclid"}),
        candidate_sanitizer=CandidateUrlSanitizer(
            non_document_extensions=frozenset({"css", "woff2", "js"}),
            non_document_query_parameters=frozenset({"ical"}),
        ),
    )


def test_breadth_first_plan_filters_and_reports_page_limit() -> None:
    """The planner should retain stable BFS order and exclude unsafe links."""
    seed = "https://example.com/"
    plan = make_planner().build_queue(
        seed,
        ScanPreferences(max_pages=3, max_depth=2),
        {
            seed: (
                DiscoveredLink("https://example.com/a?utm_source=test"),
                DiscoveredLink("https://example.com/b"),
                DiscoveredLink("https://other.example/page"),
                DiscoveredLink("https://example.com/robots", robots_allowed=False),
                DiscoveredLink("https://example.com/admin/users"),
                DiscoveredLink("https://example.com/private"),
            ),
            "https://example.com/a": (DiscoveredLink("https://example.com/a/child"),),
        },
    )

    assert [page.url for page in plan.pages] == [
        "https://example.com/",
        "https://example.com/a",
        "https://example.com/b",
    ]
    assert plan.coverage.pages_planned == 3
    assert plan.coverage.pages_eligible == 4
    assert plan.limitations == ("MAX_PAGES_REACHED",)


def test_depth_and_discovery_limits_are_explicit() -> None:
    """Depth and discovery exhaustion should never expand silently."""
    seed = "https://example.com/"
    discoveries = {
        seed: (
            DiscoveredLink("https://example.com/a"),
            DiscoveredLink("https://example.com/b"),
            DiscoveredLink("https://example.com/c"),
        ),
        "https://example.com/a": (DiscoveredLink("https://example.com/a/child"),),
    }

    depth_plan = make_planner().build_queue(
        seed,
        ScanPreferences(max_pages=10, max_depth=1),
        discoveries,
    )
    discovery_plan = make_planner(max_discovered_urls=2).build_queue(
        seed,
        ScanPreferences(max_pages=10, max_depth=2),
        discoveries,
    )

    assert "MAX_DEPTH_REACHED" in depth_plan.limitations
    assert discovery_plan.coverage.pages_discovered == 2
    assert discovery_plan.limitations == ("MAX_DISCOVERED_URLS_REACHED",)


def test_tracking_variants_share_one_page_budget_entry() -> None:
    """Configured tracking parameters should not create duplicate pages."""
    seed = "https://example.com/"
    plan = make_planner().build_queue(
        seed,
        ScanPreferences(max_pages=10, max_depth=1),
        {
            seed: (
                DiscoveredLink("https://example.com/product?id=1&utm_source=a"),
                DiscoveredLink("https://example.com/product?utm_source=b&id=1#details"),
            ),
        },
    )

    assert [page.url for page in plan.pages] == [
        "https://example.com/",
        "https://example.com/product?id=1",
    ]


def test_planner_skips_css_fonts_and_ical_without_consuming_page_budget() -> None:
    """Non-document hrefs must not occupy max_pages slots."""
    seed = "https://example.com/"
    plan = make_planner().build_queue(
        seed,
        ScanPreferences(max_pages=3, max_depth=1),
        {
            seed: (
                DiscoveredLink("https://example.com/theme.css"),
                DiscoveredLink("https://example.com/font.woff2"),
                DiscoveredLink("https://example.com/events/?ical=1"),
                DiscoveredLink("https://example.com/about"),
                DiscoveredLink("https://example.com/contact"),
            ),
        },
    )
    assert [page.url for page in plan.pages] == [
        "https://example.com/",
        "https://example.com/about",
        "https://example.com/contact",
    ]
    assert "https://example.com/theme.css" not in [page.url for page in plan.pages]


def test_sitemap_urls_fill_only_the_slots_linked_pages_leave() -> None:
    """Linked pages of every depth are planned before sitemap-only pages."""
    seed = "https://example.com/"
    plan = make_planner().build_queue(
        seed,
        ScanPreferences(max_pages=5, max_depth=2),
        {
            seed: (DiscoveredLink("https://example.com/a"),),
            "https://example.com/a": (DiscoveredLink("https://example.com/a/child"),),
        },
        sitemap_urls=(
            "https://example.com/a",
            "https://example.com/private",
            "https://example.com/orphan",
            "https://example.com/hidden",
            "https://example.com/other",
            "https://example.com/extra",
        ),
        robots_allows=lambda url: not url.endswith("/hidden"),
    )

    assert [(page.url, page.depth) for page in plan.pages] == [
        ("https://example.com/", 0),
        ("https://example.com/a", 1),
        ("https://example.com/a/child", 2),
        ("https://example.com/orphan", 1),
        ("https://example.com/other", 1),
    ]
    assert plan.limitations == (
        "MAX_PAGES_REACHED",
        "ROBOTS_DISALLOWED_URLS_SKIPPED",
    )


def test_large_sitemap_is_an_informational_ceiling_and_depth_zero_ignores_it() -> None:
    """A big sitemap must not read as an incomplete crawl."""
    seed = "https://example.com/"
    listed = tuple(f"https://example.com/{index}" for index in range(10))
    capped = make_planner(max_discovered_urls=4).build_queue(
        seed,
        ScanPreferences(max_pages=10, max_depth=1),
        {},
        sitemap_urls=listed,
    )
    seed_only = make_planner().build_queue(
        seed,
        ScanPreferences(max_pages=10, max_depth=0),
        {},
        sitemap_urls=listed,
    )

    assert len(capped.pages) == 4
    assert capped.limitations == ("SITEMAP_LIMIT_REACHED",)
    assert [page.url for page in seed_only.pages] == [seed]
