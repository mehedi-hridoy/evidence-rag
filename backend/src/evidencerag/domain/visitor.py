"""Who is asking, on the public demo (ADR-0069)."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True, kw_only=True)
class Visitor:
    owner: str  # ``v:`` plus the SHA-256 of the browser's secret, never the secret itself
    network: str  # client IP, IPv6 by /64
