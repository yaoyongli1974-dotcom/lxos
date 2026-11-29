#!/usr/bin/env python3
"""Evidence-graded APT source provenance for the LX OS package manifest.

Dpkg status records *that* a package is installed and at which version.  It does
not record where the DEB came from, whether a Release file was verified, or
whether the downloaded artifact matches the repository index.

This module implements an explicit S0-S4 ladder:

* S0 unknown            - no usable source evidence
* S1 download_observed  - a real ``Get:`` line exists
* S2 repository_attributed - download matches a Packages index and source config
* S3 signature_verified - the Release metadata has positive signature evidence
* S4 verified           - the DEB SHA256 matches the index entry

Domain classification is evidence only.  It can never produce S3 or S4.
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
DOWNLOAD_OBSERVED = "download_observed"
REPOSITORY_ATTRIBUTED = "repository_attributed"
SIGNATURE_VERIFIED = "signature_verified"
CONFLICT = "conflict"

LEVEL_S0 = "S0"
LEVEL_S1 = "S1"
LEVEL_S2 = "S2"
LEVEL_S3 = "S3"
LEVEL_S4 = "S4"

LEVEL_BY_STATUS = {
    UNKNOWN: LEVEL_S0,
    CONFLICT: LEVEL_S0,
    CONFIGURED: LEVEL_S0,
    DOWNLOAD_OBSERVED: LEVEL_S1,
    LOCAL: LEVEL_S1,
    THIRD_PARTY: LEVEL_S1,
    REPOSITORY_ATTRIBUTED: LEVEL_S2,
    SIGNATURE_VERIFIED: LEVEL_S3,
    VERIFIED: LEVEL_S4,
}

_LIST_RE = re.compile(
    r"^(?P<kind>deb|deb-src)\s+"
    r"(?:\[(?P<options>[^\]]*)\]\s+)?"
    r"(?P<uri>\S+)\s+"
    r"(?P<suite>\S+)"
    r"(?:\s+(?P<components>.*))?$"
)
_GET_RE = re.compile(
    r"^Get:\d+\s+"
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
_SIGNATURE_SUCCESS_RE = re.compile(
    r"Good signature from|Signature verified|valid signature|gpgv:\s*Good signature", re.IGNORECASE
)
_SHA256_RE = re.compile(r"^(?P<sha256>[0-9a-fA-F]{64})\s+\*?(?P<filename>\S+)$")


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
    """One real ``Get:`` line proving a DEB was fetched."""

    package: str
    version: str
    uri: str
    suite: str
    component: str
    architecture: str
    kind: str
    log_file: str
    line: int


@dataclass(frozen=True)
class ReleaseEvidence:
    """Release/InRelease metadata with explicit signature-verification evidence."""

    suite: str
    component: str
    source_file: str
    signature_success: bool
    signature_evidence: str
    signed_by: str | None = None


@dataclass(frozen=True)
class IndexRecord:
    """One Packages-index entry providing a version and artifact SHA256."""

    package: str
    version: str
    architecture: str
    filename: str
    sha256: str
    size: str
    source_file: str
    line: int
    suite: str = ""
    component: str = ""


@dataclass(frozen=True)
class DebHashRecord:
    """One sha256sum-style record for a downloaded DEB artifact."""

    sha256: str
    filename: str
    source_file: str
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
            if fields.get("trusted", "no").lower() in {"yes", "true", "1"}:
                continue
            signed_by = fields.get("signed-by")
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
                                format="deb822",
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
    """Extract actual DEB download events (``Get:`` only) from an APT log."""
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
        version = match.group("version").rstrip(",")
        results.append(
            DownloadRecord(
                package=match.group("package"),
                version=version,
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


def _release_fields_from_filename(path: Path) -> tuple[str, str]:
    """Best-effort suite/component extraction from an APT lists filename."""
    parts = path.name.split("_")
    if "dists" not in parts:
        return "", ""
    index = parts.index("dists")
    suite = parts[index + 1] if len(parts) > index + 1 else ""
    component = parts[index + 2] if len(parts) > index + 2 else ""
    if component in {"InRelease", "Release", "Packages", "Sources"}:
        component = ""
    return suite, component


def parse_release_evidence(
    paths: Iterable[Path], signature_logs: Iterable[Path], sources: list[SourceConfig]
) -> list[ReleaseEvidence]:
    """Build Release evidence; success requires explicit log proof, not file presence."""
    success_lines: list[str] = []
    for log in signature_logs:
        if not log.is_file():
            continue
        for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
            if _SIGNATURE_SUCCESS_RE.search(line):
                success_lines.append(line.strip())
    results: list[ReleaseEvidence] = []
    for path in paths:
        if not path.is_file():
            continue
        suite, component = _release_fields_from_filename(path)
        signed_by = next(
            (source.signed_by for source in sources if source.suite == suite and source.signed_by),
            None,
        )
        matching = [
            line
            for line in success_lines
            if path.name in line or (suite and suite in line) or (signed_by and signed_by in line)
        ]
        results.append(
            ReleaseEvidence(
                suite=suite,
                component=component,
                source_file=str(path),
                signature_success=bool(matching),
                signature_evidence=matching[0] if matching else "",
                signed_by=signed_by,
            )
        )
    return results


def parse_packages_index(paths: Iterable[Path]) -> list[IndexRecord]:
    """Parse Debian Packages indexes into version/hash lookup records."""
    results: list[IndexRecord] = []
    for path in paths:
        if not path.is_file():
            continue
        suite, component = _release_fields_from_filename(path)
        fields: dict[str, str] = {}
        line_number = 0
        for line_number, raw in enumerate(
            path.read_text(encoding="utf-8", errors="replace").splitlines(), start=1
        ):
            if raw.strip():
                if ":" in raw and not raw.startswith(" "):
                    key, _, value = raw.partition(":")
                    fields[key.strip()] = value.strip()
                continue
            if not fields:
                continue
            if fields.get("Package") and fields.get("Version"):
                results.append(
                    IndexRecord(
                        package=fields["Package"],
                        version=fields["Version"],
                        architecture=fields.get("Architecture", ""),
                        filename=fields.get("Filename", ""),
                        sha256=fields.get("SHA256", ""),
                        size=fields.get("Size", ""),
                        source_file=str(path),
                        line=line_number,
                        suite=suite,
                        component=component,
                    )
                )
            fields.clear()
        if fields.get("Package") and fields.get("Version"):
            results.append(
                IndexRecord(
                    package=fields["Package"],
                    version=fields["Version"],
                    architecture=fields.get("Architecture", ""),
                    filename=fields.get("Filename", ""),
                    sha256=fields.get("SHA256", ""),
                    size=fields.get("Size", ""),
                    source_file=str(path),
                    line=line_number + 1,
                    suite=suite,
                    component=component,
                )
            )
    return results


def parse_deb_hashes(paths: Iterable[Path]) -> list[DebHashRecord]:
    """Parse sha256sum-style artifact records for downloaded DEB files."""
    results: list[DebHashRecord] = []
    for path in paths:
        if not path.is_file():
            continue
        for number, line in enumerate(
            path.read_text(encoding="utf-8", errors="replace").splitlines(), start=1
        ):
            match = _SHA256_RE.match(line.strip())
            if not match:
                continue
            results.append(
                DebHashRecord(
                    sha256=match.group("sha256").lower(),
                    filename=Path(match.group("filename")).name,
                    source_file=str(path),
                    line=number,
                )
            )
    return results


def _download_evidence(record: DownloadRecord) -> str:
    return f"apt Get log {record.log_file}:{record.line} -> {record.uri}"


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


def _matching_index(
    record: DownloadRecord, architecture: str | None, indexes: list[IndexRecord]
) -> IndexRecord | None:
    for item in indexes:
        if item.package != record.package or item.version != record.version:
            continue
        if item.architecture and architecture and item.architecture != architecture:
            continue
        if item.suite and item.suite != record.suite:
            continue
        if item.component and record.component and item.component != record.component:
            continue
        return item
    return None


def _matching_release(
    record: DownloadRecord, releases: list[ReleaseEvidence]
) -> ReleaseEvidence | None:
    for release in releases:
        if release.suite and release.suite != record.suite:
            continue
        if release.component and record.component and release.component != record.component:
            continue
        return release
    return None


def build_source_evidence(
    name: str,
    version: str,
    sources: list[SourceConfig],
    downloads: list[DownloadRecord],
    signature_failures: list[str] | None = None,
    install_history: list[DownloadRecord] | None = None,
    architecture: str | None = None,
    index_records: list[IndexRecord] | None = None,
    release_evidence: list[ReleaseEvidence] | None = None,
    deb_hashes: list[DebHashRecord] | None = None,
) -> dict[str, object]:
    """Build an evidence-graded provenance block for one installed package."""
    failures = signature_failures or []
    history = install_history or []
    indexes = index_records or []
    releases = release_evidence or []
    hashes = deb_hashes or []
    evidence: list[str] = []
    repository: str | None = None
    uri: str | None = None
    suite: str | None = None
    component: str | None = None
    signature_verified: bool | None = None
    status = UNKNOWN
    artifact_sha256: str | None = None
    index_verified = False
    hash_verified = False
    signed_by: str | None = None

    version_matches = [d for d in downloads if d.package == name and d.version == version]
    wrong_arch = [
        d
        for d in version_matches
        if architecture and d.architecture and d.architecture != architecture
    ]
    matches = [d for d in version_matches if d not in wrong_arch]

    if wrong_arch:
        status = CONFLICT
        evidence.append("architecture mismatch between dpkg status and APT download record")
        evidence.extend(_download_evidence(record) for record in wrong_arch)
        repository = "unknown (architecture mismatch)"
    elif not matches:
        historical = [d for d in downloads if d.package == name]
        if historical:
            status = CONFIGURED
            repository = "APT download exists for a different version (not attributed)"
            evidence.extend(_download_evidence(record) for record in historical)
            evidence.append("no download record for the currently installed version")
        elif any(d.package == name for d in history):
            repository = "APT history install record only (no source evidence)"
            evidence.append(f"apt history install record for {name}; download source unknown")
        else:
            repository = "unknown (no download evidence)"
            evidence.append("dpkg status only; no APT Get record, Release proof, or index hash")
    else:
        uris = {record.uri for record in matches}
        if len(uris) > 1:
            status = MIXED
            evidence.extend(_download_evidence(record) for record in matches)
            repository = "multiple sources (conflicting apt Get evidence)"
        else:
            record = matches[0]
            evidence.append(_download_evidence(record))
            uri, suite, component = record.uri, record.suite, record.component

            def mentions_current(item: str) -> bool:
                return record.uri in item or re.search(rf"\b{re.escape(name)}\b", item) is not None

            failing = [item for item in failures if mentions_current(item)]
            if not failing and any("://" not in item for item in failures):
                failing = [item for item in failures if "://" not in item]
            if failing:
                signature_verified = False
                evidence.extend(f"signature verification failure: {item}" for item in failing)
                repository = f"{record.kind} (signature verification failed)"
            elif record.kind == LOCAL:
                status = LOCAL
                repository = "local DEB (apt Get evidence)"
            elif record.kind == THIRD_PARTY:
                status = THIRD_PARTY
                repository = f"third-party repository ({record.uri})"
            elif record.kind == OFFICIAL:
                config = _matching_config(record, sources)
                signed_by = config.signed_by if config else None
                release = _matching_release(record, releases)
                index = _matching_index(record, architecture or "", indexes)
                if release:
                    signature_verified = release.signature_success
                    if release.signature_success:
                        evidence.append(f"verified Release signature: {release.signature_evidence}")
                    else:
                        evidence.append(
                            "Release metadata present without verified signature: "
                            f"{release.source_file}"
                        )
                if index:
                    index_verified = True
                    artifact_sha256 = index.sha256 or None
                    evidence.append(
                        f"Packages index match {index.source_file}:{index.line} {index.version}"
                    )
                if hashes and artifact_sha256:
                    for item in hashes:
                        if (
                            item.sha256 == artifact_sha256.lower()
                            and index
                            and Path(index.filename).name == item.filename
                        ):
                            hash_verified = True
                            evidence.append(
                                f"DEB SHA256 verified in {item.source_file}:{item.line}"
                            )
                            break
                    if not hash_verified:
                        evidence.append("DEB artifact hash missing or mismatched; cannot reach S4")
                if hash_verified and signature_verified and index_verified:
                    status = VERIFIED
                    repository = (
                        "Debian official repository (Release signature + DEB SHA256 verified)"
                    )
                elif signature_verified and index_verified:
                    status = SIGNATURE_VERIFIED
                    repository = (
                        "Debian official repository (Release signature verified, hash unproven)"
                    )
                elif index_verified:
                    status = REPOSITORY_ATTRIBUTED
                    repository = (
                        "Debian official repository (Packages index attributed, signature unproven)"
                    )
                else:
                    status = DOWNLOAD_OBSERVED
                    repository = "Debian official repository (download observed only)"
            else:
                repository = f"unclassified source ({record.uri})"

    evidence_level = LEVEL_BY_STATUS.get(status, LEVEL_S0)
    return {
        "status": status,
        "evidence_level": evidence_level,
        "repository": repository,
        "uri": uri,
        "suite": suite,
        "component": component,
        "architecture": architecture,
        "signature_verified": signature_verified,
        "index_verified": index_verified,
        "hash_verified": hash_verified,
        "artifact_sha256": artifact_sha256,
        "signed_by": signed_by,
        "evidence": evidence,
    }


def summarise(records: Iterable[dict[str, object]]) -> dict[str, int]:
    """Count provenance statuses in a manifest, keeping legacy keys stable."""
    summary = {
        VERIFIED: 0,
        SIGNATURE_VERIFIED: 0,
        REPOSITORY_ATTRIBUTED: 0,
        DOWNLOAD_OBSERVED: 0,
        CONFIGURED: 0,
        LOCAL: 0,
        THIRD_PARTY: 0,
        MIXED: 0,
        CONFLICT: 0,
        UNKNOWN: 0,
    }
    for record in records:
        status = str(record.get("source_status", UNKNOWN))
        if status in summary:
            summary[status] += 1
    return summary


def summarise_levels(records: Iterable[dict[str, object]]) -> dict[str, int]:
    """Count S0-S4 evidence levels across a manifest."""
    summary = {LEVEL_S0: 0, LEVEL_S1: 0, LEVEL_S2: 0, LEVEL_S3: 0, LEVEL_S4: 0}
    for record in records:
        source = record.get("source")
        level = source.get("evidence_level", LEVEL_S0) if isinstance(source, dict) else LEVEL_S0
        if str(level) in summary:
            summary[str(level)] += 1
    return summary
