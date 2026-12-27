"""Shared immutable data models for SlopGuard."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Dependency:
    ecosystem: str
    name: str
    version: str | None = None
    file: str = ""
    line: int = 1
    raw: str = ""
    source_kind: str = "manifest"
    ref_kind: str | None = None
    subpath: str | None = None


@dataclass(frozen=True)
class HttpResponse:
    status: int
    headers: dict[str, str]
    body: bytes
    etag: str | None = None


@dataclass(frozen=True)
class LookupResult:
    exists: bool | None
    status_code: int | None = None
    url: str = ""
    created_at: str | None = None
    age_days: int | None = None
    downloads: int | None = None
    downloads_status: str = "not_applicable"
    age_status: str = "unverified_age"
    error: str | None = None
    cached: bool = False
    detail: str | None = None


@dataclass(frozen=True)
class Finding:
    rule_id: str
    severity: str
    status: str
    ecosystem: str
    name: str
    file: str
    line: int
    message: str
    registry_url: str = ""
    details: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class ScanReport:
    schema_version: str = "1.0"
    findings: tuple[Finding, ...] = ()
    checked_count: int = 0
    unverified_count: int = 0
    hard_block_count: int = 0
    warning_count: int = 0
    clean_count: int = 0
    exit_code: int = 0
