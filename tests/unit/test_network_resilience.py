"""Tests for strong post-recovery network evidence and failure classification."""

from __future__ import annotations

import qemu_runtime_probe as probe
from boot_status import PASS


def records_from(output: str) -> dict[str, str]:
    return {record.name: record.status for record in probe.build_records(output, {"valid": True})}


def diagnostics_from(output: str) -> dict[str, str]:
    return {record.name: record.status for record in probe.classify_failures(output)}


BASELINE = """\
inet 10.0.2.15/24 brd 10.0.2.255 scope global dynamic ens3
default via 10.0.2.2 dev ens3
getent hosts deb.debian.org
HTTP=200
HTTPS=200
"""

RECOVERED = """\
LINKDOWN_CARRIER=0
DOWNDNS=
DOWNHTTP=000
DOWNHTTPS=000
LINKUP_CARRIER=1
REIP=10.0.2.15/24
REDNS=151.101.2.132
REHTTP=200
REHTTPS=200
"""


def test_required_checks_include_recovery_triplet() -> None:
    for name in ("network_tcp_http", "network_https_tls", "network_recovery"):
        assert name in probe.REQUIRED


def test_recovery_requires_post_outage_tcp_and_tls() -> None:
    records = records_from(BASELINE + RECOVERED)
    assert records["network_recovery"] == PASS
    assert records["network_tcp_http"] == PASS
    assert records["network_https_tls"] == PASS


def test_pre_outage_success_does_not_prove_recovery() -> None:
    # Old probe accepted any 'deb.debian.org' string, including the pre-down
    # lookup; the new one must stay NOT VERIFIED without RE* evidence.
    records = records_from(BASELINE + "LINKDOWN_CARRIER=0\nLINKUP_CARRIER=1\ninet 10.0.2.15/24\n")
    assert records["network_recovery"] != PASS


def test_recovery_without_http_is_not_a_pass() -> None:
    records = records_from(BASELINE + RECOVERED.replace("REHTTP=200", "REHTTP=000"))
    assert records["network_recovery"] != PASS


def test_recovery_without_tls_is_not_a_pass() -> None:
    records = records_from(BASELINE + RECOVERED.replace("REHTTPS=200", "REHTTPS=000"))
    assert records["network_recovery"] != PASS


def test_failure_classification_reports_dns_and_http_outage() -> None:
    diagnostics = diagnostics_from(BASELINE + RECOVERED)
    assert diagnostics["network_dns_failure"] == PASS
    assert diagnostics["network_tcp_failure"] == PASS
    assert diagnostics["network_tls_failure"] == PASS
    assert diagnostics["external_network_blocked"] == PASS


def test_failure_classification_detects_total_outage() -> None:
    diagnostics = diagnostics_from(
        "LINKDOWN_CARRIER=0\nLINKUP_CARRIER=1\nREHTTP=000\nREHTTPS=000\n"
    )
    assert diagnostics["network_http_failure"] == "FAIL"
    assert diagnostics["external_network_blocked"] == "FAIL"
    assert diagnostics["network_recovery_timeout"] == "FAIL"


def test_missing_link_evidence_is_not_a_success() -> None:
    diagnostics = diagnostics_from("HTTP=200\nHTTPS=200\n")
    assert diagnostics["network_recovery_timeout"] != PASS


def test_noisy_serial_prefixes_do_not_contradict_diagnostics() -> None:
    # Real serial output can prefix marker lines with bracketed-paste codes.
    # Anchored regexes previously reported DNS/TLS FAIL while the required
    # recovery check said PASS on the very same output.
    echoed = (
        "lxos@lxos-live:~$ printf 'REHTTP=%{http_code}\\n' \"$x\"\r\n"
        "lxos@lxos-live:~$ printf 'REIP=%s\\n' \"$(ip -4 addr)\"\r\n"
    )
    noisy = echoed + "".join(
        f"\x1b[?2004l{line}\r\n" for line in (BASELINE + RECOVERED).splitlines()
    )
    assert records_from(noisy)["network_recovery"] == PASS
    diagnostics = diagnostics_from(noisy)
    for name in (
        "network_dhcp_failure",
        "network_dns_failure",
        "network_tcp_failure",
        "network_tls_failure",
        "external_network_blocked",
    ):
        assert diagnostics[name] == PASS, (name, diagnostics[name])
