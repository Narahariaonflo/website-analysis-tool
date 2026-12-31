"""Build the Target Policy service from settings."""

from __future__ import annotations

from application.policy_services.target_policy import TargetPolicyService
from config.settings import Settings
from ports.outbound.dns_resolver import DnsResolverPort


def build_target_policy(
    settings: Settings,
    resolver: DnsResolverPort,
) -> TargetPolicyService:
    """Return the configured policy over the given resolver."""
    return TargetPolicyService(
        resolver=resolver,
        allowed_ports=settings.allowed_target_ports,
        denied_domains=settings.denied_target_domains,
        max_url_length_bytes=settings.max_url_length_bytes,
        allow_loopback_targets=settings.allow_loopback_targets,
    )
