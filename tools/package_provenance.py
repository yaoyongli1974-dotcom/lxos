#!/usr/bin/env python3
"""Evidence-based APT source provenance for the LX OS package manifest.

Dpkg status records *that* a package is installed and at which version.  They do
not record where the DEB was downloaded from, whether a Release file was
verified, or whether the repository was official.  This module keeps those two
facts apart:

* installation facts come from dpkg status;
* source facts require APT download logs, sources configuration, or both.

No source status is inferred from a package name or version alone.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

OFFICIAL = "official"
THIRD_PARTY = "third_party"
LOCAL = "local"
UNKNOWN = "unknown"

VERIFIED = "verified"
CONFIGURED = "configured"
MIXED = "mixed"

_LIST_RE = re.compile(
    r"^(?P<kind>deb|deb-src)\s+"
    r"(?:\[(?P<options>[^\]]*)\]\s+)?"
    r"(?P<uri>\S+)\s+"
    r"(?P<suite>\S+)"
    r"(?:\s+(?P<components>.*))?$"
)
_GET_RE = re.compile(
    r"^(?:Get|Hit|Del):\d+\s+"
    r"(?P<uri>\S+)\s+"
    r"(?P<suite_component>\S+)\s+"
    r"(?P<architecture>\S+)\s+"
    r"(?P<package>[a-z0-9][a-z0-9+.-]*)\s+"
    r"(?P<version>\S+)"
)
_HISTORY_RE = re.compile(
    r"^(?:Install|Upgrade|Downgrade):\s+"
    r"(?P<package>[a-z0-9][a-z0-9+.-]*)(?::(?P<architecture>\S+))?\s+"
    r"\((?P<version>[^)\s]+)"
)
_SIGNATURE_PATTERNS = (
    "NO_PUBKEY",
    "signatures couldn't be verified",
    "signatures could not be verified",
    "The following signatures were invalid",
    "is not valid yet",
    "InRelease is not valid",
    "Release file expired",
)


@dataclass(frozen=True)
class SourceConfig:
    """One repository component configured in APT (deb822 or .list format)."""

    uri: str
    suite: str
    component: str
    kind: str
    signed_by: str | None
    source_file: str
    format: str
    is_source: bool = False


@dataclass(frozen=True)
class DownloadRecord:
    """One APT download log line proving a DEB was actually fetched."""

    package: str
    version: str
    uri: str
    suite: str
    component: str
    architecture: str
    kind: str
    log_file: str
    line: int


def classify_uri(uri: str) -> str:
    """Classify a repository URI by evidence, never by package metadata."""
    if not uri:
        return UNKNOWN
    if uri.startswith("file:"):
        return LOCAL
    host = uri.split("://", 1)[-1].split("/", 1)[0].split("@")[-1].split(":", 1)[0].lower()
    if host == "debian.org" or host.endswith(".debian.org"):
        return OFFICIAL
    if re.fullmatch(r"[a-z0-9][a-z0-9.-]*", host):
        return THIRD_PARTY
    return UNKNOWN


def _options(options: str | None) -> tuple[str | None, bool]:
    signed_by: str | None = None
    enabled = True
    for option in (options or "").split():
        if option.startswith("signed-by="):
            signed_by = option.split("=", 1)[1]
        elif option == "trusted=yes":
            enabled = False  # explicitly unauthenticated: cannot prove signature
    return signed_by, enabled


def parse_sources_file(path: Path) -> list[SourceConfig]:
    """Parse one sources.list(.d) file or one deb822 .sources file."""
    if not path.is_file():
        return []
    text = path.read_text(encoding="utf-8", errors="replace")
    results: list[SourceConfig] = []
    if path.name.endswith(".sources"):
        for block in re.split(r"\n\s*\n", text):
            fields: dict[str, str] = {}
            last_key = ""
            for line in block.splitlines():
                stripped = line.strip()
                if not stripped or stripped.startswith("#"):
                    continue
                if line[:1].isspace() and last_key:
                    fields[last_key] += " " + stripped
                    continue
                if ":" not in stripped:
                    continue
                key, _, value = stripped.partition(":")
                last_key = key.strip().lower()
                fields[last_key] = value.strip()
            if fields.get("enabled", "yes").lower() in {"no", "false", "0"}:
                continue
            signed_by = fields.get("signed-by")
            format_name = "deb822"
            for uri in fields.get("uris", "").split():
                uri_kind = classify_uri(uri)
                for suite in fields.get("suites", "").split():
                    components = fields.get("components", "").split() or [""]
                    for component in components:
                        results.append(
                            SourceConfig(
                                uri=uri,
                                suite=suite,
                                component=component,
                                kind=uri_kind,
                                signed_by=signed_by,
                                source_file=str(path),
                                format=format_name,
                            )
                        )
        return results

    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        match = _LIST_RE.match(stripped)
        if not match:
            continue
        signed_by, authenticated = _options(match.group("options"))
        if not authenticated:
            continue
        suite_component = match.group("suite")
        suite, _, embedded_component = suite_component.partition("/")
        components = (match.group("components") or "").split()
        if embedded_component and not components:
            components = [embedded_component]
        for component in components or [""]:
            results.append(
                SourceConfig(
                    uri=match.group("uri"),
                    suite=suite,
                    component=component,
                    kind=classify_uri(match.group("uri")),
                    signed_by=signed_by,
                    source_file=str(path),
                    format="list",
                    is_source=match.group("kind") == "deb-src",
                )
            )
    return results


def parse_sources_dir(path: Path) -> list[SourceConfig]:
    """Read all APT source files in a directory (including sources.list.d)."""
    if not path.is_dir():
        return []
    results: list[SourceConfig] = []
    candidates = [path / "sources.list"]
    candidates.extend(sorted(path.glob("*.sources")))
    candidates.extend(sorted(path.glob("*.list")))
    nested = path / "sources.list.d"
    if nested.is_dir():
        candidates.extend(sorted(p for p in nested.iterdir() if p.is_file()))
    for candidate in candidates:
        results.extend(parse_sources_file(candidate))
    return results


def parse_apt_log(path: Path) -> list[DownloadRecord]:
    """Extract actual DEB download events from an APT term.log-style file."""
    if not path.is_file():
        return []
    results: list[DownloadRecord] = []
    for number, line in enumerate(
        path.read_text(encoding="utf-8", errors="replace").splitlines(), start=1
    ):
        match = _GET_RE.match(line.strip())
        if not match:
            continue
        suite, _, component = match.group("suite_component").partition("/")
        uri = match.group("uri")
        results.append(
            DownloadRecord(
                package=match.group("package"),
                version=match.group("version"),
                uri=uri,
                suite=suite,
                component=component,
                architecture=match.group("architecture"),
                kind=classify_uri(uri),
                log_file=str(path),
                line=number,
            )
        )
    return results


def parse_apt_history(path: Path) -> list[DownloadRecord]:
    """Read APT install/upgrade lines (installation evidence, not source evidence)."""
    if not path.is_file():
        return []
    results: list[DownloadRecord] = []
    for number, line in enumerate(
        path.read_text(encoding="utf-8", errors="replace").splitlines(), start=1
    ):
        match = _HISTORY_RE.match(line.strip())
        if not match:
            continue
        results.append(
            DownloadRecord(
                package=match.group("package"),
                version=match.group("version"),
                uri="",
                suite="",
                component="",
                architecture=match.group("architecture") or "",
                kind=UNKNOWN,
                log_file=str(path),
                line=number,
            )
        )
    return results


def find_signature_failures(paths: Iterable[Path]) -> list[str]:
    """Collect Release/signature verification failures from APT logs."""
    failures: list[str] = []
    for path in paths:
        if not path.is_file():
            continue
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if any(pattern.lower() in line.lower() for pattern in _SIGNATURE_PATTERNS):
                failures.append(f"{path}: {line.strip()}")
    return failures


def _download_evidence(record: DownloadRecord) -> str:
    return f"apt download log {record.log_file}:{record.line} -> {record.uri}"


def _matching_config(record: DownloadRecord, sources: list[SourceConfig]) -> SourceConfig | None:
    for source in sources:
        if (
            source.uri == record.uri
            and source.suite == record.suite
            and (
                not source.component or not record.component or source.component == record.component
            )
        ):
            return source
    return None


def build_source_evidence(
    name: str,
    version: str,
    sources: list[SourceConfig],
    downloads: list[DownloadRecord],
    signature_failures: list[str] | None = None,
    install_history: list[DownloadRecord] | None = None,
) -> dict[str, object]:
    """Build a provenance block for one installed package.

    Status is derived only from supplied evidence.  A package without a
    matching download record is never called "Debian official".
    """
    failures = signature_failures or []
    history = install_history or []
    matches = [d for d in downloads if d.package == name and d.version == version]
    evidence: list[str] = []
    repository: str | None = None
    uri: str | None = None
    suite: str | None = None
    component: str | None = None
    signature_verified: bool | None = None

    if matches:
        uris = {record.uri for record in matches}
        if len(uris) > 1:
            status = MIXED
            evidence.extend(_download_evidence(record) for record in matches)
            repository = "multiple sources (apt download evidence)"
        else:
            record = matches[0]
            evidence.append(_download_evidence(record))
            uri, suite, component = record.uri, record.suite, record.component

            def mentions_current(item: str) -> bool:
                return record.uri in item or re.search(rf"\b{re.escape(name)}\b", item) is not None

            failing = [item for item in failures if mentions_current(item)]
            # A generic failure that names neither a URI nor a package makes every
            # download in that log untrustworthy.  Failures about other packages
            # are not silently generalised to this one.
            if not failing and any("://" not in item for item in failures):
                failing = [item for item in failures if "://" not in item]
            if failing:
                status = UNKNOWN
                signature_verified = False
                evidence.extend(f"signature verification failure: {item}" for item in failing)
                repository = f"{record.kind} (signature verification failed)"
            else:
                config = _matching_config(record, sources)
                if config and config.signed_by:
                    signature_verified = True
                    evidence.append(f"explicit Release signing key: {config.signed_by}")
                if record.kind == OFFICIAL:
                    repository = "Debian official repository (apt download evidence)"
                    status = VERIFIED
                elif record.kind == LOCAL:
                    repository = "local DEB (apt download evidence)"
                    status = LOCAL
                elif record.kind == THIRD_PARTY:
                    repository = f"third-party repository ({record.uri})"
                    status = THIRD_PARTY
                else:
                    repository = f"unclassified source ({record.uri})"
                    status = UNKNOWN
    else:
        historical = [d for d in downloads if d.package == name]
        if historical:
            status = CONFIGURED
            repository = (
                "APT source has historical download record for this package (version mismatch)"
            )
            evidence.extend(_download_evidence(record) for record in historical)
            evidence.append("no download record for the currently installed version")
        elif any(d.package == name for d in history):
            status = UNKNOWN
            repository = "APT history install record only (no source evidence)"
            evidence.append(f"apt history install record for {name}; download source unknown")
        else:
            status = UNKNOWN
            repository = "unknown (no download evidence)"
            evidence.append("dpkg status only; no APT download or source evidence")

    return {
        "status": status,
        "repository": repository,
        "uri": uri,
        "suite": suite,
        "component": component,
        "signature_verified": signature_verified,
        "evidence": evidence,
    }


def summarise(records: Iterable[dict[str, object]]) -> dict[str, int]:
    """Count provenance statuses in a manifest."""
    summary = {
        VERIFIED: 0,
        CONFIGURED: 0,
        LOCAL: 0,
        THIRD_PARTY: 0,
        MIXED: 0,
        UNKNOWN: 0,
    }
    for record in records:
        status = str(record.get("source_status", UNKNOWN))
        if status in summary:
            summary[status] += 1
    return summary
