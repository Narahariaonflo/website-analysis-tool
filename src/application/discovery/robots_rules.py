"""RFC 9309 robots.txt parsing and matching.

``urllib.robotparser`` is not used: it has no ``*``/``$`` support and applies
the first matching rule instead of the longest.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
import string
from typing import Dict, List, Set, Tuple
from urllib.parse import quote, urlsplit


_PRODUCT_TOKEN = re.compile(r"[A-Za-z_-]+")
_PERCENT_OCTET = re.compile(r"%([0-9A-Fa-f]{2})")
_WILDCARD_RUN = re.compile(r"\*{2,}")
_UNRESERVED = frozenset(string.ascii_letters + string.digits + "-._~")
_KEEP_UNQUOTED = "!#$%&'()*+,/:;=?@[]"
_ANY_AGENT = "*"
DEFAULT_MAX_RULES = 2_000
# Longer paths cannot be matched cheaply, so they are not crawled.
_MAX_MATCHED_CHARS = 8_192

Rule = Tuple[bool, str]


@dataclass(frozen=True)
class RobotsRules:
    """The rule group that applies to one user agent, plus declared sitemaps."""

    rules: Tuple[Rule, ...] = ()
    sitemaps: Tuple[str, ...] = ()
    truncated: bool = False

    @classmethod
    def parse(
        cls,
        text: str,
        user_agent: str,
        max_rules: int = DEFAULT_MAX_RULES,
    ) -> "RobotsRules":
        """Select the groups naming this agent's product token, else ``*``.

        Only our two candidate groups are stored, each rule once, so memory
        does not grow with the number of ``User-agent`` lines.
        """
        token = product_token(user_agent)
        groups: Dict[str, Dict[Rule, None]] = {}
        sitemaps: List[str] = []
        agents: Set[str] = set()
        overflowed: Set[str] = set()
        in_rules = False
        for raw_line in text.lstrip("\ufeff").splitlines():
            key, separator, value = raw_line.split("#", 1)[0].partition(":")
            if not separator:
                continue
            key, value = key.strip().lower(), value.strip()
            if key == "user-agent":
                if in_rules:
                    agents, in_rules = set(), False
                agent = product_token(value)
                if agent in (token, _ANY_AGENT):
                    agents.add(agent)
                    groups.setdefault(agent, {})
            elif key in {"allow", "disallow"}:
                in_rules = True
                if value and agents:
                    rule = (key == "allow", _pattern(value))
                    for agent in agents:
                        if rule in groups[agent]:
                            continue
                        if len(groups[agent]) < max_rules:
                            groups[agent][rule] = None
                        else:
                            overflowed.add(agent)
            elif key == "sitemap" and value:
                sitemaps.append(value)
        chosen = token if token in groups else _ANY_AGENT
        return cls(
            rules=tuple(groups.get(chosen, {})),
            sitemaps=tuple(dict.fromkeys(sitemaps)),
            truncated=chosen in overflowed,
        )

    def allows(self, url: str) -> bool:
        """Apply the longest matching rule; Allow wins a tie."""
        parts = urlsplit(url)
        path = parts.path or "/"
        if path == "/robots.txt" or not self.rules:
            return True
        # "?" with an empty query still belongs to the URL that gets matched.
        query = f"?{parts.query}" if "?" in url.split("#", 1)[0] else ""
        if len(path) + len(query) > _MAX_MATCHED_CHARS:
            return False
        # The browser resolves dot segments before it requests the path.
        target = _literal(_remove_dot_segments(_canonical(path)) + _canonical(query))
        best_length, allowed = -1, True
        for allow, pattern in self.rules:
            length = len(pattern)
            if length < best_length or (length == best_length and not allow):
                continue
            if _matches(pattern, target):
                best_length, allowed = length, allow
        return allowed


def product_token(user_agent: str) -> str:
    """Return the lower-cased product token of a user agent or group line."""
    if user_agent.startswith(_ANY_AGENT):
        return _ANY_AGENT
    match = _PRODUCT_TOKEN.match(user_agent)
    return match.group(0).lower() if match else ""


def _canonical(value: str) -> str:
    """Percent-encode consistently so equivalent spellings compare equal."""

    def _octet(match: "re.Match[str]") -> str:
        char = chr(int(match.group(1), 16))
        return char if char in _UNRESERVED else match.group(0).upper()

    return _PERCENT_OCTET.sub(_octet, quote(value, safe=_KEEP_UNQUOTED))


def _pattern(value: str) -> str:
    """Canonicalise a rule; only ``*`` and a trailing ``$`` stay operators."""
    anchor = "$" if value.endswith("$") else ""
    body = _canonical(value[: len(value) - len(anchor)]).replace("$", "%24")
    # Runs of "*" mean one "*" and would otherwise cost time per URL.
    return _WILDCARD_RUN.sub("*", body) + anchor


def _literal(target: str) -> str:
    """Encode URL characters that rules spell ``%2A`` and ``%24``."""
    return target.replace("*", "%2A").replace("$", "%24")


def _remove_dot_segments(path: str) -> str:
    """Resolve ``.`` and ``..`` segments (RFC 3986 section 5.2.4)."""
    segments = path.split("/")
    resolved: List[str] = []
    for segment in segments:
        if segment == "..":
            if len(resolved) > 1:
                resolved.pop()
        elif segment != ".":
            resolved.append(segment)
    if segments[-1] in (".", ".."):
        resolved.append("")
    return "/".join(resolved) or "/"


def _matches(pattern: str, target: str) -> bool:
    """Match ``*`` and trailing ``$`` without backtracking regexes."""
    anchored = pattern.endswith("$")
    parts = (pattern[:-1] if anchored else pattern).split("*")
    if not target.startswith(parts[0]):
        return False
    position = len(parts[0])
    if len(parts) == 1:
        return not anchored or position == len(target)
    for part in parts[1:-1]:
        found = target.find(part, position)
        if found < 0:
            return False
        position = found + len(part)
    if anchored:
        return target.endswith(parts[-1]) and len(target) - len(parts[-1]) >= position
    return target.find(parts[-1], position) >= 0
