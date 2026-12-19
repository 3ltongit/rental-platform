"""Ora e aplikacionit. Thirret si `clock.utcnow()` (jo e importuar me emër), që testet
të mund ta zëvendësojnë: p.sh. për të regjistruar një kthim pas datës së rezervimit."""

from datetime import UTC, datetime


def utcnow() -> datetime:
    return datetime.now(UTC)
