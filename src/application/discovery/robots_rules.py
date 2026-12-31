"""RFC 9309 robots.txt parsing and matching.

``urllib.robotparser`` is not used: it has no ``*``/``$`` support and applies
the first matching rule instead of the longest.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
import string
from typing import Dict, List, Tuple
from urllib.parse import quote, urlsplit


_PRODUCT_TOKEN = re.compile(r"[A-Za-z_-]+")
_PERCENT_OCTET = re.compile(r"%([0-9A-Fa-f]{2})")
_WILDCARD_RUN = re.compile(r"\*{2,}")
_UNRESERVED = frozenset(string.ascii_letters + string.digits + "-._~")
_KEEP_UNQUOTED = "!#$%&'()*+,/:;=?@[]"
_ANY_AGENT = "*"

Rule = Tuple[bool, str]


@dataclass(frozen=True)
class RobotsRules:
    """The rule group that applies to one user agent, plus declared sitemaps."""

    rules: Tuple[Rule, ...] = ()
    sitemaps: Tuple[str, ...] = ()

    @classmethod
    def parse(cls, text: str, user_agent: str) -> "RobotsRules":
        """Select the groups naming this agent's product token, else ``*``."""
        groups: Dict[str, List[Rule]] = {}
        sitemaps: List[str] = []
        agents: List[str] = []
        in_rules = False
        for raw_line in text.lstrip("\ufeff").splitlines():
            key, separator, value = raw_line.split("#", 1)[0].partition(":")
            if not separator:
                continue
            key, value = key.strip().lower(), value.strip()
            if key == "user-agent":
                if in_rules:
                    agents, in_rules = [], False
                agent = product_token(value)
                agents.append(agent)
                groups.setdefault(agent, [])
            elif key in {"allow", "disallow"}:
                in_rules = True
                if value:
                    # Runs of "*" mean one "*" and would otherwise cost time per URL.
                    pattern = _WILDCARD_RUN.sub("*", _canonical(value))
                    for agent in agents:
                        groups[agent].append((key == "allow", pattern))
            elif key == "sitemap" and value:
                sitemaps.append(value)
        token = product_token(user_agent)
        selected = groups[token] if token in groups else groups.get(_ANY_AGENT, [])
        return cls(rules=tuple(selected), sitemaps=tuple(dict.fromkeys(sitemaps)))

    def allows(self, url: str) -> bool:
        """Apply the longest matching rule; Allow wins a tie."""
        parts = urlsplit(url)
        path = parts.path or "/"
        if path == "/robots.txt":
            return True
        target = _canonical(f"{path}?{parts.query}" if parts.query else path)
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
