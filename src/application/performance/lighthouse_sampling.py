"""Choose which planned pages receive a Lighthouse measurement."""

from __future__ import annotations

from typing import Sequence, Tuple


def select_lighthouse_pages(
    seed_url: str,
    planned_urls: Sequence[str],
    max_pages: int,
) -> Tuple[Tuple[str, ...], int]:
    """Return measured URLs (seed first) and how many planned URLs were omitted."""
    if max_pages < 1:
        return (), len(planned_urls)
    stable = tuple(dict.fromkeys(planned_urls))
    if not stable:
        return (), 0
    chosen: list[str] = []
    if seed_url in stable:
        chosen.append(seed_url)
    for url in stable:
        if url in chosen:
            continue
        if len(chosen) >= max_pages:
            break
        chosen.append(url)
    omitted = max(0, len(stable) - len(chosen))
    return tuple(chosen), omitted