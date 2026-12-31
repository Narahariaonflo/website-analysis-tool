"""Shared fixtures for outbound adapter tests."""

from __future__ import annotations

from typing import Iterator, Tuple

import pytest

from tests.support.ssrf_sites import Site, public_and_internal


@pytest.fixture()
def bare_sites() -> Iterator[Tuple[Site, Site]]:
    """An allowed site with no robots.txt or sitemap, and a forbidden one."""
    with public_and_internal() as (public, internal):
        public.statuses.update({"/robots.txt": 404, "/sitemap.xml": 404})
        yield public, internal
