"""Tests for the dual-path cloud Release Gate probe (LXOS-012 TASK-1)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import test_release_gate as gate_tests

import build_execution_evidence as bee
import release_gate as rg
import release_gate_path_probe as probe

TOOL = Path(__file__).resolve().parents[2] / "tools" / "release_gate_path_probe.py"
SECRET = "super-secret-value-that-must-never-appear"
KEY = gate_tests.TEST_KEY
ISO_SHA = gate_tests.ISO_SHA
WORKFLOW = gate_tests.BASE_IDENTITY["workflow"]


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def _source_repo(tmp_path: Path, name: str = "source") -> tuple[Path, str]:
    root = tmp_path / name
    root.mkdir(parents=True)
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "probe@example.invalid")
    _git(root, "config", "user.name", "Probe Test")
    _git(root, "commit", "-q", "--allow-empty", "-m", "base")
    head = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    return root, head


def _evidence(tmp_path: Path, commit: str, *, with_repro: bool = True) -> Path:
    root = tmp_path / "evidence"
    (root / "iso").mkdir(parents=True)
    (root / "release").mkdir(parents=True)
    (root / "iso" / "lxos-test-amd64.iso").write_bytes(gate_tests.ISO_BYTES)
    index = {
        "schema_version": 1,
        "files": [
            {
                "path": "iso/lxos-test-amd64.iso",
                "sha256": ISO_SHA,
                "size": len(gate_tests.ISO_BYTES),
            }
        ],
    }
    (root / "release" / "artifact-index.json").write_text(json.dumps(index), encoding="utf-8")
    (root / "iso" / "build-identity.json").write_text(
        json.dumps({"source_commit": commit}), encoding="utf-8"
    )
    if with_repro:
        (root / "release" / "reproducibility.json").write_text(
            json.dumps({"verdict": "FUNCTIONALLY_REPRODUCIBLE"}), encoding="utf-8"
        )
    return root


def _replace_commit(node: Any, old: str, new: str) -> None:
    if isinstance(node, dict):
        for key, value in node.items():
            if isinstance(value, str) and value == old:
                node[key] = new
            else:
                _replace_commit(value, old, new)
    elif isinstance(node, list):
        for index, value in enumerate(node):
            if isinstance(value, str) and value == old:
                node[index] = new
            else:
                _replace_commit(value, old, new)


def _full_evidence(tmp_path: Path, commit: str) -> Path:
    """Build evidence that the *real* release gate can accept."""
    root = _evidence(tmp_path, commit)
    generated_root = tmp_path / "generated"
    generated_root.mkdir(parents=True, exist_ok=True)
    _, generated = gate_tests._fixture(generated_root)
    for label, relative in rg.EVIDENCE_DEFAULTS.items():
        if label not in generated:
            continue
        document = json.loads(generated[label].read_text(encoding="utf-8"))
        _replace_commit(document, gate_tests.BASE_IDENTITY["commit"], commit)
        if label == "execution":
            document["platform_attestation"] = bee.sign_platform_attestation(document, key=KEY)
        document["report_sha256"] = rg._canonical_hash(document)
        destination = root / relative.removeprefix("build/")
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(
            json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
    return root


def _key_file(directory: Path, key: bytes = KEY) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "verify.key"
    path.write_bytes(key)
    path.chmod(0o600)
    return path


def _stub(
    tmp_path: Path,
    *,
    a_rc: int = 1,
    b_rc: int = 0,
    leak: bool = False,
    forge: bool = False,
) -> Path:
    """Explicit test-only gate double; it produces authentic-looking reports."""
    script = tmp_path / "fake_gate.py"
    script.write_text(
        "#!/usr/bin/env python3\n"
        "import hashlib, json, sys\n"
        f"A_RC={a_rc}\nB_RC={b_rc}\nFORGE={forge!r}\n"
        f"SECRET={SECRET!r}\nLEAK={leak!r}\n"
        "args=sys.argv[1:]\n"
        "def opt(name):\n"
        "    return args[args.index(name)+1] if name in args else ''\n"
        "out=opt('--output')\n"
        "commit=opt('--expected-commit')\n"
        "workflow=opt('--expected-workflow')\n"
        "with open(opt('--iso'),'rb') as stream:\n"
        "    iso_sha=hashlib.sha256(stream.read()).hexdigest()\n"
        "report={\n"
        "    'schema_version':2,\n"
        "    'identity_anchor':{'commit':('f'*40 if FORGE else commit),"
        "'workflow':workflow,'iso_sha256':iso_sha},\n"
        "    'expected_commit':commit,'expected_workflow':workflow,\n"
        "    'worktree_expectation':opt('--worktree-expectation'),\n"
        "    'verification_root':opt('--verification-root'),\n"
        "    'checks':[{'check_id':'release.worktree','status':'PASS'}],\n"
        "    'overall':('RELEASE_BLOCKED' if 'path_a' in out else 'RELEASE_READY'),\n"
        "}\n"
        "payload={k:v for k,v in report.items() if k!='report_sha256'}\n"
        "report['report_sha256']=hashlib.sha256(json.dumps(payload,sort_keys=True,"
        "separators=(',',':')).encode()).hexdigest()\n"
        "open(out,'w').write(json.dumps(report,sort_keys=True))\n"
        "print(out+': '+report['overall'])\n"
        "if LEAK:\n"
        "    print(SECRET, file=sys.stderr)\n"
        "sys.exit(A_RC if 'path_a' in out else B_RC)\n",
        encoding="utf-8",
    )
    script.chmod(0o755)
    return script


def _probe(
    tmp_path: Path,
    source: Path,
    head: str,
    *,
    evidence: Path | None = None,
    gate_script: Path | None = None,
    attestation_key: Path | None = None,
) -> dict[str, Any]:
    return probe.run_probe(
        evidence or _evidence(tmp_path, head),
        commit=head,
        workflow=WORKFLOW,
        attestation_key=attestation_key,
        gate_script=gate_script,
        source_repo=source,
    )


# --- original probe behaviours (kept and strengthened) ---


def test_both_paths_succeed(tmp_path: Path) -> None:
    source, head = _source_repo(tmp_path)
    document = _probe(tmp_path, source, head, gate_script=_stub(tmp_path))
    assert document["overall"] == probe.PASS
    assert document["path_a"]["exit_code"] != 0
    assert document["path_b"]["exit_code"] == 0
    assert document["path_a"]["overall"] == "RELEASE_BLOCKED"
    assert document["path_b"]["overall"] == "RELEASE_READY"


def test_path_a_must_block(tmp_path: Path) -> None:
    source, head = _source_repo(tmp_path)
    document = _probe(tmp_path, source, head, gate_script=_stub(tmp_path, a_rc=0))
    assert document["overall"] == probe.FAIL
    assert "path_a_blocked" in [c["name"] for c in document["checks"] if c["status"] == probe.FAIL]


def test_path_b_must_release(tmp_path: Path) -> None:
    source, head = _source_repo(tmp_path)
    document = _probe(tmp_path, source, head, gate_script=_stub(tmp_path, b_rc=1))
    assert document["overall"] == probe.FAIL
    assert "path_b_ready" in [c["name"] for c in document["checks"] if c["status"] == probe.FAIL]


def test_missing_reproducibility_is_not_verified(tmp_path: Path) -> None:
    source, head = _source_repo(tmp_path)
    document = _probe(
        tmp_path,
        source,
        head,
        evidence=_evidence(tmp_path, head, with_repro=False),
        gate_script=_stub(tmp_path),
    )
    assert document["overall"] == probe.NOT_VERIFIED
    assert document["path_a"]["exit_code"] == -1
    assert document["path_b"]["exit_code"] == -1


def test_stderr_secret_is_never_copied_into_report(tmp_path: Path) -> None:
    source, head = _source_repo(tmp_path)
    document = _probe(tmp_path, source, head, gate_script=_stub(tmp_path, leak=True))
    assert SECRET not in json.dumps(document)
    assert document["path_a"]["stderr"].startswith("sha256=")
    assert "<REDACTED>" in document["path_a"]["stderr"]


def test_report_hash_is_canonical(tmp_path: Path) -> None:
    source, head = _source_repo(tmp_path)
    document = _probe(tmp_path, source, head, gate_script=_stub(tmp_path))
    clone = dict(document)
    declared = str(clone.pop("report_sha256"))
    assert probe._canonical_hash(clone) == declared
    assert rg._canonical_hash(clone) == declared


def test_cli_exit_codes(tmp_path: Path) -> None:
    source, head = _source_repo(tmp_path)
    output = tmp_path / "probe.json"
    result = subprocess.run(
        [
            sys.executable,
            str(TOOL),
            "--evidence-root",
            str(_evidence(tmp_path, head)),
            "--commit",
            head,
            "--workflow",
            WORKFLOW,
            "--source-repo",
            str(source),
            "--gate-script",
            str(_stub(tmp_path)),
            "--output",
            str(output),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(output.read_text(encoding="utf-8"))["overall"] == probe.PASS


# --- LXOS-012 TASK-1: real gate in real isolated git worktrees ---


def test_real_gate_reaches_release_ready_in_isolated_worktrees(tmp_path: Path) -> None:
    source, head = _source_repo(tmp_path)
    document = _probe(
        tmp_path,
        source,
        head,
        evidence=_full_evidence(tmp_path, head),
        attestation_key=_key_file(tmp_path),
    )
    assert document["overall"] == probe.PASS
    assert document["worktree_expectation"] == "isolated"
    assert document["path_a"]["exit_code"] != 0
    assert document["path_a"]["overall"] == "RELEASE_BLOCKED"
    assert document["path_b"]["exit_code"] == 0
    assert document["path_b"]["overall"] == "RELEASE_READY"
    assert "release_gate.py" in document["path_b"]["command_argv"][1]
    assert "--verification-root" in document["path_b"]["command_argv"]
    assert document["path_b"]["worktree_head"] == head
    assert document["path_b"]["identity_anchor"]["commit"] == head
    assert document["path_b"]["identity_anchor"]["workflow"] == WORKFLOW
    assert document["path_b"]["identity_anchor"]["iso_sha256"] == ISO_SHA
    assert document["path_b"]["iso_sha256"] == ISO_SHA
    assert "<PROBE_TEMP>" in document["path_b"]["gate_report_path"]
    assert len(document["path_b"]["gate_report_sha256"]) == 64
    assert document["path_b"]["stdout"].startswith("sha256=")
    assert all(check["status"] != probe.FAIL for check in document["checks"]), document["checks"]


def test_real_gate_path_a_block_is_caused_by_corruption(tmp_path: Path, monkeypatch: Any) -> None:
    source, head = _source_repo(tmp_path)
    monkeypatch.setattr(probe, "_corrupt_reproducibility", lambda _build_root: None)
    document = _probe(
        tmp_path,
        source,
        head,
        evidence=_full_evidence(tmp_path, head),
        attestation_key=_key_file(tmp_path),
    )
    assert document["path_a"]["overall"] == "RELEASE_READY"
    assert document["path_a"]["exit_code"] == 0
    assert document["overall"] == probe.FAIL
    assert "path_a_blocked" in [
        check["name"] for check in document["checks"] if check["status"] == probe.FAIL
    ]


def test_real_gate_path_b_without_key_is_not_ready(tmp_path: Path) -> None:
    source, head = _source_repo(tmp_path)
    document = _probe(tmp_path, source, head, evidence=_full_evidence(tmp_path, head))
    assert document["path_b"]["overall"] == "RELEASE_NOT_VERIFIED"
    assert document["path_b"]["exit_code"] != 0
    assert document["overall"] == probe.FAIL


def test_real_gate_path_b_with_wrong_key_is_blocked(tmp_path: Path) -> None:
    source, head = _source_repo(tmp_path)
    wrong = _key_file(tmp_path / "wrong-key", b"a-different-trust-root-key-0123456789")
    document = _probe(
        tmp_path, source, head, evidence=_full_evidence(tmp_path, head), attestation_key=wrong
    )
    assert document["path_b"]["overall"] == "RELEASE_BLOCKED"
    assert document["overall"] == probe.FAIL


def test_dirty_worktree_blocks_probe(tmp_path: Path, monkeypatch: Any) -> None:
    source, head = _source_repo(tmp_path)
    create = probe._create_worktree

    def dirty_create(
        source_repo: Path, destination: Path, commit: str
    ) -> tuple[Path | None, str, str]:
        worktree, head_sha, problem = create(source_repo, destination, commit)
        if worktree is not None:
            (worktree / "uncommitted.txt").write_text("dirty\n", encoding="utf-8")
        return worktree, head_sha, problem

    monkeypatch.setattr(probe, "_create_worktree", dirty_create)
    document = _probe(
        tmp_path,
        source,
        head,
        evidence=_full_evidence(tmp_path, head),
        attestation_key=_key_file(tmp_path),
    )
    assert document["overall"] == probe.FAIL
    assert document["path_b"]["overall"] == "RELEASE_BLOCKED"
    assert document["path_b"]["exit_code"] != 0
    assert not any(
        check["status"] == probe.PASS
        for check in document["checks"]
        if check["name"] == "path_b_ready"
    )


def test_missing_git_info_is_not_verified(tmp_path: Path) -> None:
    no_git = tmp_path / "not-a-repo"
    no_git.mkdir()
    document = probe.run_probe(
        _evidence(tmp_path, "a" * 40),
        commit="a" * 40,
        workflow=WORKFLOW,
        gate_script=_stub(tmp_path),
        source_repo=no_git,
    )
    assert document["overall"] == probe.NOT_VERIFIED
    assert document["path_a"]["exit_code"] == -1
    assert document["path_b"]["exit_code"] == -1
    assert "source_repository" in [
        check["name"] for check in document["checks"] if check["status"] == probe.NOT_VERIFIED
    ]


def test_evidence_commit_missing_from_source_repository(tmp_path: Path) -> None:
    source, _head = _source_repo(tmp_path)
    document = _probe(
        tmp_path,
        source,
        "b" * 40,
        evidence=_evidence(tmp_path, "b" * 40),
        gate_script=_stub(tmp_path),
    )
    assert document["overall"] == probe.NOT_VERIFIED
    assert "source_commit" in [
        check["name"] for check in document["checks"] if check["status"] == probe.NOT_VERIFIED
    ]


def test_forged_gate_report_is_not_accepted(tmp_path: Path) -> None:
    source, head = _source_repo(tmp_path)
    document = _probe(tmp_path, source, head, gate_script=_stub(tmp_path, forge=True))
    assert document["overall"] == probe.NOT_VERIFIED
    assert document["path_b"]["overall"] == "RELEASE_READY"  # claimed, but not trusted
    statuses = {check["name"]: check["status"] for check in document["checks"]}
    assert statuses["path_b_report_integrity"] == probe.NOT_VERIFIED
    assert statuses["path_b_ready"] == probe.NOT_VERIFIED


def test_no_expected_verdict_is_written_into_probe_report(tmp_path: Path) -> None:
    source, head = _source_repo(tmp_path)
    document = _probe(tmp_path, source, head, gate_script=_stub(tmp_path))
    assert not any(key.startswith("expected_") for key in document)
    assert not any(key.startswith("expected_") for key in document["path_a"])
    assert not any(key.startswith("expected_") for key in document["path_b"])
    assert all(
        check["status"] in {probe.PASS, probe.FAIL, probe.NOT_VERIFIED}
        for check in document["checks"]
    )
