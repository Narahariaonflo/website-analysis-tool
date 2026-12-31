"""SSRF-safe target policy service."""

from __future__ import annotations

from ipaddress import IPv4Address, IPv6Address, ip_address, ip_network
from typing import FrozenSet, Union
from urllib.parse import urlsplit

from domain.value_objects.operational import PolicyDecision
from ports.outbound.dns_resolver import DnsResolverPort


# Ranges `ipaddress.is_global` reports as public on a supported Python version.
_BLOCKED_NETWORKS = tuple(
    ip_network(cidr)
    for cidr in (
        "168.63.129.16/32",  # Azure platform endpoint
        "192.88.99.0/24",  # deprecated 6to4 relay anycast
        "3fff::/20",  # documentation
    )
)
# DNS64 answers embed the real IPv4 destination in the low 32 bits.
_NAT64_PREFIX = ip_network("64:ff9b::/96")


class TargetPolicyService:
    """Validate URL syntax, DNS answers, and public-address policy."""

    def __init__(
        self,
        resolver: DnsResolverPort,
        allowed_ports: FrozenSet[int],
        denied_domains: FrozenSet[str],
        max_url_length_bytes: int,
        allow_loopback_targets: bool = False,
    ) -> None:
        """Store injected policy and controlled resolver."""
        self._resolver = resolver
        self._allowed_ports = allowed_ports
        self._denied_domains = denied_domains
        self._max_url_length_bytes = max_url_length_bytes
        self._allow_loopback_targets = allow_loopback_targets

    def evaluate(self, target_url: str) -> PolicyDecision:
        """Return a fail-closed decision without connecting to the target."""
        try:
            target_length = len(target_url.encode("utf-8"))
        except UnicodeError:
            return self._deny("INVALID_HOST", "target hostname is invalid")
        if target_length > self._max_url_length_bytes:
            return self._deny("URL_TOO_LONG", "target URL exceeds configured length")

        try:
            parsed = urlsplit(target_url)
            port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
        except ValueError:
            return self._deny("MALFORMED_URL", "target URL is malformed")

        if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
            return self._deny("UNSUPPORTED_TARGET", "only absolute HTTP(S) URLs are allowed")
        if parsed.username is not None or parsed.password is not None:
            return self._deny("USERINFO_FORBIDDEN", "URL user information is not allowed")
        if parsed.fragment:
            return self._deny("FRAGMENT_FORBIDDEN", "URL fragments are not allowed")
        try:
            hostname = parsed.hostname.encode("idna").decode("ascii").lower().rstrip(".")
        except UnicodeError:
            return self._deny("INVALID_HOST", "target hostname is invalid")
        loopback_literal = self._allow_loopback_targets and hostname == "127.0.0.1"
        if port not in self._allowed_ports and not loopback_literal:
            return self._deny("PORT_NOT_ALLOWED", "target port is not allowed")
        if self._is_denied_domain(hostname):
            return self._deny("DOMAIN_NOT_ALLOWED", "target hostname is not allowed")

        try:
            addresses = self._resolver.resolve(hostname, port)
        except OSError:
            return self._deny("DNS_RESOLUTION_FAILED", "target hostname could not be resolved")
        if not addresses:
            return self._deny("DNS_RESOLUTION_FAILED", "target hostname has no addresses")

        approved: list[str] = []
        for raw_address in addresses:
            try:
                address = ip_address(raw_address)
            except ValueError:
                return self._deny("INVALID_DNS_ANSWER", "resolver returned an invalid address")
            normalized = self._normalize_mapped_address(address)
            if loopback_literal and normalized.is_loopback:
                approved.append(str(normalized))
                continue
            if not self._is_public(normalized):
                return self._deny("NON_PUBLIC_ADDRESS", "target resolves to a non-public address")
            approved.append(str(normalized))

        return PolicyDecision(
            allowed=True,
            code="TARGET_ALLOWED",
            approved_addresses=tuple(sorted(set(approved))),
        )

    def _is_denied_domain(self, hostname: str) -> bool:
        """Return whether a host equals or is below a denied domain."""
        if hostname == "localhost" or hostname.endswith(".local"):
            return True
        return any(
            hostname == domain or hostname.endswith(f".{domain}")
            for domain in self._denied_domains
        )

    @staticmethod
    def _normalize_mapped_address(
        address: Union[IPv4Address, IPv6Address],
    ) -> Union[IPv4Address, IPv6Address]:
        """Normalize IPv4-mapped IPv6 before public-address checks."""
        if isinstance(address, IPv6Address) and address.ipv4_mapped is not None:
            return address.ipv4_mapped
        return address

    @staticmethod
    def _is_public(address: Union[IPv4Address, IPv6Address]) -> bool:
        """Return whether an address is an ordinary public unicast destination."""
        if address.version == 6 and address in _NAT64_PREFIX:
            address = IPv4Address(int(address) & 0xFFFFFFFF)
        return not (
            not address.is_global
            or address.is_multicast
            or address.is_reserved
            or getattr(address, "is_site_local", False)
            or any(address in network for network in _BLOCKED_NETWORKS)
        )

    @staticmethod
    def _deny(code: str, reason: str) -> PolicyDecision:
        """Build a safe terminal deny decision."""
        return PolicyDecision(allowed=False, code=code, reason=reason)
