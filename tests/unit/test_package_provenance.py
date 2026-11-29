"""Unit tests for evidence-graded package provenance (S0-S4)."""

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

SHA256 = "a" * 64
INDEX = f"""\
Package: systemd
Version: 257.7-1
Architecture: amd64
Filename: pool/main/s/systemd/systemd_257.7-1_amd64.deb
Size: 8000
SHA256: {SHA256}

"""

RELEASE = """\
Origin: Debian
Suite: trixie
Codename: trixie
Components: main
Architectures: amd64
"""

SIGNATURE_OK = """\
Get:1 http://deb.debian.org/debian trixie/main amd64 systemd 257.7-1 [8000 kB]
gpgv: Good signature from "Debian Archive Automatic Signing Key (13/trixie)" using \
/usr/share/keyrings/debian-archive-keyring.gpg
"""


def setup(
    tmp_path: Path,
    sources: str,
    log: str | None,
    history: str | None = None,
    *,
    release: bool = False,
    index: bool = False,
    deb_hash: str | None = None,
    signature_log: str | None = None,
) -> tuple:
    apt = tmp_path / "etc" / "apt"
    apt.mkdir(parents=True)
    (apt / "sources.list").write_text(sources, encoding="utf-8")
    logs: list[Path] = []
    histories: list[Path] = []
    if log is not None:
        path = tmp_path / "term.log"
        path.write_text(log, encoding="utf-8")
        logs.append(path)
    if signature_log is not None:
        path = tmp_path / "signature.log"
        path.write_text(signature_log, encoding="utf-8")
        logs.append(path)
    if history is not None:
        path = tmp_path / "history.log"
        path.write_text(history, encoding="utf-8")
        histories.append(path)
    releases: list[Path] = []
    if release:
        path = tmp_path / "deb.debian.org_debian_dists_trixie_InRelease"
        path.write_text(RELEASE, encoding="utf-8")
        releases.append(path)
    indexes: list[Path] = []
    if index:
        path = tmp_path / "deb.debian.org_debian_dists_trixie_main_binary-amd64_Packages"
        path.write_text(INDEX, encoding="utf-8")
        indexes.append(path)
    hashes: list[Path] = []
    if deb_hash is not None:
        path = tmp_path / "deb-sha256.txt"
        path.write_text(f"{deb_hash}  systemd_257.7-1_amd64.deb\n", encoding="utf-8")
        hashes.append(path)
    sources_config = p.parse_sources_dir(apt)
    downloads = [record for item in logs for record in p.parse_apt_log(item)]
    records = [record for item in histories for record in p.parse_apt_history(item)]
    failures = p.find_signature_failures(logs + histories)
    release_evidence = p.parse_release_evidence(releases, logs, sources_config)
    index_records = p.parse_packages_index(indexes)
    hash_records = p.parse_deb_hashes(hashes)
    return (
        sources_config,
        downloads,
        records,
        failures,
        release_evidence,
        index_records,
        hash_records,
    )


def evidence_for(
    name: str, version: str, context: tuple, architecture: str | None = None
) -> dict[str, object]:
    (
        sources,
        downloads,
        history,
        failures,
        release_evidence,
        index_records,
        hash_records,
    ) = context
    return p.build_source_evidence(
        name,
        version,
        sources,
        downloads,
        failures,
        history,
        architecture,
        index_records,
        release_evidence,
        hash_records,
    )


def test_official_download_is_observed_not_verified(tmp_path: Path) -> None:
    result = evidence_for("systemd", "257.7-1", setup(tmp_path, SOURCES, TERM_LOG), "amd64")
    assert result["status"] == p.DOWNLOAD_OBSERVED
    assert result["evidence_level"] == p.LEVEL_S1
    assert "deb.debian.org" in str(result["uri"])
    assert "apt Get log" in str(result["evidence"])


def test_third_party_download_is_not_official(tmp_path: Path) -> None:
    result = evidence_for(
        "fcitx5", "5.1.11-1", setup(tmp_path, THIRD_PARTY_SOURCES, TERM_LOG), "amd64"
    )
    assert result["status"] == p.THIRD_PARTY
    assert "packages.example.org" in str(result["repository"])


def test_local_deb_is_local(tmp_path: Path) -> None:
    local_log = "Get:1 file:/local/repo ./ all libfoo 1.0 [1 kB]\n"
    local_sources = "deb [trusted=yes] file:/local/repo ./\n"
    result = evidence_for("libfoo", "1.0", setup(tmp_path, local_sources, local_log), "all")
    assert result["status"] == p.LOCAL


def test_dpkg_status_alone_is_unknown(tmp_path: Path) -> None:
    result = evidence_for("systemd", "257.7-1", setup(tmp_path, SOURCES, None), "amd64")
    assert result["status"] == p.UNKNOWN
    assert result["evidence_level"] == p.LEVEL_S0
    assert "dpkg status only" in str(result["evidence"])


def test_multiple_candidate_sources_are_mixed(tmp_path: Path) -> None:
    extra = "Get:5 https://mirror.example.net/debian trixie/main amd64 systemd 257.7-1 [8000 kB]\n"
    result = evidence_for("systemd", "257.7-1", setup(tmp_path, SOURCES, TERM_LOG + extra), "amd64")
    assert result["status"] == p.MIXED


def test_missing_repository_metadata_cannot_verify(tmp_path: Path) -> None:
    result = evidence_for("systemd", "257.7-1", setup(tmp_path, "", TERM_LOG), "amd64")
    assert result["status"] == p.DOWNLOAD_OBSERVED
    assert result["signature_verified"] is None
    assert result["repository"] == "Debian official repository (download observed only)"


def test_signature_failure_prevents_verified_status(tmp_path: Path) -> None:
    bad_log = TERM_LOG + (
        "W: GPG error: http://deb.debian.org/debian trixie InRelease: NO_PUBKEY ABCD\n"
    )
    result = evidence_for("systemd", "257.7-1", setup(tmp_path, SOURCES, bad_log), "amd64")
    assert result["status"] == p.UNKNOWN
    assert result["signature_verified"] is False
    assert any("signature verification failure" in item for item in result["evidence"])


def test_missing_apt_log_is_unknown(tmp_path: Path) -> None:
    result = evidence_for(
        "systemd", "257.7-1", setup(tmp_path, SOURCES, None, HISTORY_LOG), "amd64"
    )
    assert result["status"] == p.UNKNOWN
    assert "apt history install record" in str(result["evidence"])


def test_architecture_mismatch_is_conflict(tmp_path: Path) -> None:
    result = evidence_for("multiarch-lib", "1.0-1", setup(tmp_path, SOURCES, TERM_LOG), "amd64")
    assert result["status"] == p.CONFLICT
    assert "architecture mismatch" in str(result["evidence"])


def test_upgrade_without_new_download_is_configured(tmp_path: Path) -> None:
    result = evidence_for("upgraded", "2.0-1", setup(tmp_path, SOURCES, TERM_LOG), "amd64")
    assert result["status"] == p.CONFIGURED
    assert "different version" in str(result["repository"])


def test_signed_by_alone_is_not_signature_proof(tmp_path: Path) -> None:
    apt = tmp_path / "etc" / "apt"
    apt.mkdir(parents=True)
    (apt / "lxos.sources").write_text(DEB822_SOURCES, encoding="utf-8")
    log = tmp_path / "term.log"
    log.write_text("Get:1 https://deb.debian.org/debian trixie/main amd64 foo 1.0 [1 kB]\n")
    sources = p.parse_sources_dir(apt)
    downloads = p.parse_apt_log(log)
    result = p.build_source_evidence("foo", "1.0", sources, downloads, architecture="amd64")
    assert result["status"] == p.DOWNLOAD_OBSERVED
    assert result["signature_verified"] is None
    assert result["signed_by"] == "/usr/share/keyrings/debian-archive-keyring.gpg"


def test_index_match_is_repository_attributed(tmp_path: Path) -> None:
    context = setup(
        tmp_path,
        DEB822_SOURCES,
        TERM_LOG,
        release=True,
        index=True,
        signature_log=TERM_LOG,
    )
    result = evidence_for("systemd", "257.7-1", context, "amd64")
    assert result["status"] == p.REPOSITORY_ATTRIBUTED
    assert result["evidence_level"] == p.LEVEL_S2
    assert result["index_verified"] is True
    assert result["signature_verified"] is False
    assert result["artifact_sha256"] == SHA256


def test_release_signature_proof_is_s3(tmp_path: Path) -> None:
    context = setup(
        tmp_path,
        DEB822_SOURCES,
        TERM_LOG,
        release=True,
        index=True,
        signature_log=SIGNATURE_OK,
    )
    result = evidence_for("systemd", "257.7-1", context, "amd64")
    assert result["status"] == p.SIGNATURE_VERIFIED
    assert result["evidence_level"] == p.LEVEL_S3
    assert result["signature_verified"] is True
    assert result["hash_verified"] is False


def test_deb_hash_match_is_s4_verified(tmp_path: Path) -> None:
    context = setup(
        tmp_path,
        DEB822_SOURCES,
        TERM_LOG,
        release=True,
        index=True,
        deb_hash=SHA256,
        signature_log=SIGNATURE_OK,
    )
    result = evidence_for("systemd", "257.7-1", context, "amd64")
    assert result["status"] == p.VERIFIED
    assert result["evidence_level"] == p.LEVEL_S4
    assert result["hash_verified"] is True


def test_deb_hash_mismatch_never_reaches_s4(tmp_path: Path) -> None:
    context = setup(
        tmp_path,
        DEB822_SOURCES,
        TERM_LOG,
        release=True,
        index=True,
        deb_hash="b" * 64,
        signature_log=SIGNATURE_OK,
    )
    result = evidence_for("systemd", "257.7-1", context, "amd64")
    assert result["status"] == p.SIGNATURE_VERIFIED
    assert result["hash_verified"] is False
    assert any("hash missing or mismatched" in item for item in result["evidence"])


def test_compatibility_fields_present(tmp_path: Path) -> None:
    result = evidence_for("systemd", "257.7-1", setup(tmp_path, SOURCES, TERM_LOG), "amd64")
    fields = (
        "status",
        "evidence_level",
        "repository",
        "uri",
        "suite",
        "component",
        "signature_verified",
        "artifact_sha256",
        "evidence",
    )
    for field in fields:
        assert field in result
