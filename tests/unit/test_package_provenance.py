"""Unit tests for evidence-based package provenance."""

from __future__ import annotations

from pathlib import Path

import package_provenance as p

STATUS = """\
Package: systemd
Status: install ok installed
Version: 257.7-1
Architecture: amd64
Installed-Size: 8000

Package: fcitx5
Status: install ok installed
Version: 5.1.11-1
Architecture: amd64
Installed-Size: 2000

Package: multiarch-lib
Status: install ok installed
Version: 1.0-1
Architecture: i386
Installed-Size: 100

Package: upgraded
Status: install ok installed
Version: 2.0-1
Architecture: amd64
Installed-Size: 50

"""

SOURCES = """\
deb http://deb.debian.org/debian trixie main
deb http://security.debian.org/debian-security trixie-security main
"""

THIRD_PARTY_SOURCES = """\
deb http://packages.example.org/repo trixie main
"""

DEB822_SOURCES = """\
Types: deb
URIs: https://deb.debian.org/debian
Suites: trixie
Components: main
Signed-By: /usr/share/keyrings/debian-archive-keyring.gpg

Types: deb
URIs: file:/local/repo
Suites: local
Components: main
"""

TERM_LOG = """\
Get:1 http://deb.debian.org/debian trixie/main amd64 systemd 257.7-1 [8000 kB]
Get:2 http://deb.debian.org/debian trixie/main i386 multiarch-lib 1.0-1 [100 kB]
Get:3 http://packages.example.org/repo trixie/main amd64 fcitx5 5.1.11-1 [2000 kB]
Get:4 http://deb.debian.org/debian trixie/main amd64 upgraded 1.0-1 [50 kB]
"""

HISTORY_LOG = """\
Start-Date: 2026-01-01
Install: systemd:amd64 (257.7-1)
End-Date: 2026-01-01
"""


def setup(tmp_path: Path, sources: str, log: str | None, history: str | None = None) -> tuple:
    apt = tmp_path / "etc" / "apt"
    apt.mkdir(parents=True)
    (apt / "sources.list").write_text(sources, encoding="utf-8")
    logs: list[Path] = []
    histories: list[Path] = []
    if log is not None:
        path = tmp_path / "term.log"
        path.write_text(log, encoding="utf-8")
        logs.append(path)
    if history is not None:
        path = tmp_path / "history.log"
        path.write_text(history, encoding="utf-8")
        histories.append(path)
    sources_config = p.parse_sources_dir(apt)
    downloads = [record for item in logs for record in p.parse_apt_log(item)]
    records = [record for item in histories for record in p.parse_apt_history(item)]
    failures = p.find_signature_failures([*logs, *histories])
    return sources_config, downloads, records, failures


def evidence_for(name: str, version: str, context: tuple) -> dict[str, object]:
    sources, downloads, history, failures = context
    return p.build_source_evidence(name, version, sources, downloads, failures, history)


def test_official_download_is_verified(tmp_path: Path) -> None:
    result = evidence_for("systemd", "257.7-1", setup(tmp_path, SOURCES, TERM_LOG))
    assert result["status"] == p.VERIFIED
    assert "deb.debian.org" in str(result["uri"])
    assert "apt download log" in str(result["evidence"])


def test_third_party_download_is_not_official(tmp_path: Path) -> None:
    result = evidence_for("fcitx5", "5.1.11-1", setup(tmp_path, THIRD_PARTY_SOURCES, TERM_LOG))
    assert result["status"] == p.THIRD_PARTY
    assert "packages.example.org" in str(result["repository"])


def test_local_deb_is_local(tmp_path: Path) -> None:
    local_log = "Get:1 file:/local/repo ./ all libfoo 1.0 [1 kB]\n"
    local_sources = "deb [trusted=yes] file:/local/repo ./\n"
    result = evidence_for("libfoo", "1.0", setup(tmp_path, local_sources, local_log))
    assert result["status"] == p.LOCAL


def test_dpkg_status_alone_is_unknown(tmp_path: Path) -> None:
    result = evidence_for("systemd", "257.7-1", setup(tmp_path, SOURCES, None))
    assert result["status"] == p.UNKNOWN
    assert "dpkg status only" in str(result["evidence"])


def test_multiple_candidate_sources_are_mixed(tmp_path: Path) -> None:
    extra = "Get:5 https://mirror.example.net/debian trixie/main amd64 systemd 257.7-1 [8000 kB]\n"
    result = evidence_for("systemd", "257.7-1", setup(tmp_path, SOURCES, TERM_LOG + extra))
    assert result["status"] == p.MIXED


def test_missing_repository_metadata_still_uses_download_uri(tmp_path: Path) -> None:
    result = evidence_for("systemd", "257.7-1", setup(tmp_path, "", TERM_LOG))
    assert result["status"] == p.VERIFIED
    assert result["uri"] == "http://deb.debian.org/debian"


def test_signature_failure_prevents_verified_status(tmp_path: Path) -> None:
    bad_log = TERM_LOG + (
        "W: GPG error: http://deb.debian.org/debian trixie InRelease: NO_PUBKEY ABCD\n"
    )
    result = evidence_for("systemd", "257.7-1", setup(tmp_path, SOURCES, bad_log))
    assert result["status"] == p.UNKNOWN
    assert result["signature_verified"] is False
    assert any("signature verification failure" in item for item in result["evidence"])


def test_missing_apt_log_is_unknown(tmp_path: Path) -> None:
    result = evidence_for("systemd", "257.7-1", setup(tmp_path, SOURCES, None, HISTORY_LOG))
    assert result["status"] == p.UNKNOWN
    assert "apt history install record" in str(result["evidence"])


def test_multiarch_package_is_classified(tmp_path: Path) -> None:
    result = evidence_for("multiarch-lib", "1.0-1", setup(tmp_path, SOURCES, TERM_LOG))
    assert result["status"] == p.VERIFIED


def test_upgrade_without_new_download_is_configured(tmp_path: Path) -> None:
    result = evidence_for("upgraded", "2.0-1", setup(tmp_path, SOURCES, TERM_LOG))
    assert result["status"] == p.CONFIGURED
    assert "version mismatch" in str(result["repository"])


def test_deb822_signed_by_gives_signature_evidence(tmp_path: Path) -> None:
    apt = tmp_path / "etc" / "apt"
    apt.mkdir(parents=True)
    (apt / "lxos.sources").write_text(DEB822_SOURCES, encoding="utf-8")
    log = tmp_path / "term.log"
    log.write_text("Get:1 https://deb.debian.org/debian trixie/main amd64 foo 1.0 [1 kB]\n")
    sources = p.parse_sources_dir(apt)
    downloads = p.parse_apt_log(log)
    result = p.build_source_evidence("foo", "1.0", sources, downloads)
    assert result["status"] == p.VERIFIED
    assert result["signature_verified"] is True


def test_compatibility_fields_present(tmp_path: Path) -> None:
    result = evidence_for("systemd", "257.7-1", setup(tmp_path, SOURCES, TERM_LOG))
    fields = (
        "status",
        "repository",
        "uri",
        "suite",
        "component",
        "signature_verified",
        "evidence",
    )
    for field in fields:
        assert field in result
